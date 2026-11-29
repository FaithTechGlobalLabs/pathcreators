"""The GitHub App's webhooks: the signature check and the events PathCreators acts on (ADR-004).

GitHub signs each delivery with HMAC-SHA256 over the raw body, keyed with the App's webhook
secret, in ``X-Hub-Signature-256: sha256=<hex>``. ``verify_signature`` checks it on the raw
bytes **before** anything is parsed, compares in constant time, and rejects a missing or
malformed header.

Events (``parse_event``, after the signature is good):

* ``member`` ``added``: an outside collaborator **accepted** the invitation (GIT-05 "accepted");
* ``member`` ``removed``: their access was removed (by us, or by an org owner on GitHub);
* ``member`` ``edited``: their permission changed;
* ``organization`` ``member_added`` / ``member_removed`` / ``member_invited``: org membership.
  Unused while builders are outside collaborators (D-14), parsed so an owner adding a builder
  to the org by hand is visible.

Payloads are validated with githubkit's webhook models (generated from GitHub's schema). People
are identified by their numeric id: logins can be renamed.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from typing import Any, Literal

from githubkit import webhooks as gh_webhooks
from pydantic import ValidationError

SIGNATURE_HEADER = "X-Hub-Signature-256"
EVENT_HEADER = "X-GitHub-Event"
DELIVERY_HEADER = "X-GitHub-Delivery"
HANDLED_EVENTS = frozenset({"member", "organization"})
_HEX = frozenset("0123456789abcdef")


class BadSignatureError(Exception):
    """The delivery isn't signed with our webhook secret (or not signed at all)."""


class BadPayloadError(Exception):
    """The delivery is signed but doesn't match GitHub's schema for its event."""


def sign(secret: str, body: bytes) -> str:
    """The ``X-Hub-Signature-256`` value GitHub would send for ``body``."""
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def verify_signature(secret: str, body: bytes, header: str | None) -> None:
    """Raise ``BadSignatureError`` unless ``header`` is a valid signature of ``body``."""
    if not secret:
        raise BadSignatureError("no webhook secret configured")
    if header is None:
        raise BadSignatureError("missing X-Hub-Signature-256")
    prefix, _, digest = header.partition("=")
    if prefix != "sha256" or len(digest) != 64 or not set(digest) <= _HEX:
        raise BadSignatureError("malformed X-Hub-Signature-256")
    expected = sign(secret, body)
    # Compare bytes: compare_digest refuses non-ASCII str with TypeError (a 500, not a 401).
    if not hmac.compare_digest(expected.encode(), header.encode("utf-8", "surrogateescape")):
        raise BadSignatureError("signature mismatch")


@dataclass(frozen=True)
class CollaboratorEvent:
    kind: Literal["accepted", "removed", "permission_changed"]
    repo_full_name: str
    repo_id: int
    user_login: str
    user_id: int
    role: str | None
    installation_id: int | None


@dataclass(frozen=True)
class OrgMembershipEvent:
    kind: Literal["member_added", "member_removed", "member_invited"]
    org: str
    user_login: str
    user_id: int | None
    installation_id: int | None


Event = CollaboratorEvent | OrgMembershipEvent

_MEMBER_KIND: dict[str, Literal["accepted", "removed", "permission_changed"]] = {
    "added": "accepted",
    "removed": "removed",
    "edited": "permission_changed",
}


def parse_event(event_name: str, body: bytes) -> Event | None:
    """Parse a verified delivery. None for events and actions PathCreators ignores."""
    if event_name not in HANDLED_EVENTS:
        return None
    try:
        evt: Any = gh_webhooks.parse(event_name, body)
    except (ValidationError, ValueError) as exc:
        raise BadPayloadError(f"{event_name}: payload doesn't match GitHub's schema") from exc
    inst = getattr(evt, "installation", None)
    inst_id = inst.id if inst else None
    if event_name == "member":
        kind = _MEMBER_KIND.get(evt.action)
        if kind is None or evt.member is None:
            return None
        role = None
        changes = getattr(evt, "changes", None)
        if changes is not None and getattr(changes, "role_name", None):
            role = changes.role_name.to
        elif changes is not None and getattr(changes, "permission", None):
            role = getattr(changes.permission, "to", None)
        return CollaboratorEvent(
            kind,
            evt.repository.full_name,
            evt.repository.id,
            evt.member.login,
            evt.member.id,
            role,
            inst_id,
        )
    action = evt.action
    if action not in ("member_added", "member_removed", "member_invited"):
        return None
    if action == "member_invited":
        user = getattr(evt, "user", None)
        login = user.login if user else (evt.invitation.login or "")
        uid = user.id if user else None
    else:
        login, uid = evt.membership.user.login, evt.membership.user.id
    return OrgMembershipEvent(action, evt.organization.login, login or "", uid, inst_id)
