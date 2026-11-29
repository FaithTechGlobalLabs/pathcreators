"""The App's webhooks: signature check and the domain events PathCreators cares about.

GitHub signs each delivery with HMAC-SHA256 over the raw body, keyed with the App's webhook
secret, in ``X-Hub-Signature-256: sha256=<hex>``. Check it on the raw bytes before parsing,
with a constant-time compare, and reject anything unsigned.

Events:

- ``member`` ``added``    an outside collaborator **accepted** the invitation (GIT-05 "accepted")
- ``member`` ``removed``  their access was removed (by us, or by an org owner in the UI)
- ``member`` ``edited``   their permission changed
- ``organization`` ``member_added`` / ``member_removed`` / ``member_invited``: org membership.
  Not used while members are outside collaborators (D-14); parsed so a change of that
  decision needs no new plumbing, and so an owner adding a builder to the org is visible.

Payloads are validated with githubkit's webhook models (generated from GitHub's schema).
Users are identified by their numeric id: logins can be renamed.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from typing import Literal

from githubkit import webhooks as gh_webhooks
from pydantic import ValidationError


class BadSignatureError(Exception):
    pass


class BadPayloadError(Exception):
    pass


def verify_signature(secret: str, body: bytes, header: str | None) -> None:
    if not header or not header.startswith("sha256="):
        raise BadSignatureError("missing or malformed X-Hub-Signature-256")
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    # Compare bytes: compare_digest rejects non-ASCII str with TypeError (a 500, not a 401).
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

_MEMBER_KIND = {"added": "accepted", "removed": "removed", "edited": "permission_changed"}


def parse_event(event_name: str, body: bytes) -> Event | None:
    """Parse a verified delivery. None for events and actions PathCreators ignores."""
    if event_name not in ("member", "organization"):
        return None
    try:
        evt = gh_webhooks.parse(event_name, body)  # type: ignore[call-overload]
    except (ValidationError, ValueError) as exc:
        raise BadPayloadError(f"{event_name}: payload does not match GitHub's schema") from exc
    inst = getattr(evt, "installation", None)
    inst_id = inst.id if inst else None
    if event_name == "member":
        if evt.member is None:
            return None
        role = None
        changes = getattr(evt, "changes", None)
        if changes is not None and getattr(changes, "role_name", None):
            role = changes.role_name.to
        elif changes is not None and getattr(changes, "permission", None):
            perm = changes.permission
            role = getattr(perm, "to", None)
        return CollaboratorEvent(
            _MEMBER_KIND[evt.action],  # type: ignore[arg-type]
            evt.repository.full_name,
            evt.repository.id,
            evt.member.login,
            evt.member.id,
            role,
            inst_id,
        )
    if evt.action not in ("member_added", "member_removed", "member_invited"):
        return None
    if evt.action == "member_invited":
        user = getattr(evt, "user", None)
        login = user.login if user else evt.invitation.login
        uid = user.id if user else None
    else:
        login, uid = evt.membership.user.login, evt.membership.user.id
    return OrgMembershipEvent(evt.action, evt.organization.login, login or "", uid, inst_id)  # type: ignore[arg-type]
