"""The ``IdentityProvider`` interface (ADR-006).

A provider proves who someone is and returns a ``VerifiedIdentity``. It never creates
users or sessions: the sign-in service does that, so a second provider (Pathfinder OIDC,
say) only has to implement ``start`` and ``complete``.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, Protocol, runtime_checkable

from pathcreators.domain.users.identity import EMAIL_ISSUER, VerifiedIdentity

__all__ = [
    "EMAIL_ISSUER",
    "CodeProof",
    "Failure",
    "FailureReason",
    "IdentityProvider",
    "LinkProof",
    "Proof",
    "RequestMeta",
    "StartResult",
    "SupportsLinkPreview",
    "VerifiedIdentity",
]


@dataclass(frozen=True)
class RequestMeta:
    ip: str
    user_agent: str | None = None


@dataclass(frozen=True)
class LinkProof:
    token: str


@dataclass(frozen=True)
class CodeProof:
    email: str
    code: str


Proof = LinkProof | CodeProof


class FailureReason(StrEnum):
    INVALID = "invalid"
    """Wrong, expired or already used. One reason on purpose: no oracle for attackers."""
    TOO_MANY_ATTEMPTS = "too_many_attempts"
    """Too many codes tried for this address; codes stop working for a while. The link in
    the email still works."""
    RATE_LIMITED = "rate_limited"
    """Too many attempts from this network."""


@dataclass(frozen=True)
class Failure:
    reason: FailureReason


@dataclass(frozen=True)
class StartResult:
    """What ``start`` did. Only for logs and tests: callers must never tell the person."""

    sent: bool
    next_path: str | None = None


class IdentityProvider(Protocol):
    issuer: str

    async def start(
        self,
        email: str,
        meta: RequestMeta,
        *,
        next_path: str | None = None,
        purpose: Literal["sign_in", "delete_account"] = "sign_in",
    ) -> StartResult:
        """Begin a sign-in (send the email). Never reveals whether the address is known.
        ``delete_account``: the same code, in an email that says it is for deleting the
        account (and carries no sign-in link)."""
        ...

    async def complete(
        self, proof: Proof, meta: RequestMeta
    ) -> tuple[VerifiedIdentity, str | None] | Failure:
        """Check a proof. On success, the identity and the page to return to."""
        ...


@runtime_checkable
class SupportsLinkPreview(Protocol):
    """A provider whose links can say who they sign in as, before they are used (so the
    confirm page can show it and a planted link can't silently swap accounts)."""

    async def preview_link(self, token: str, meta: RequestMeta) -> str | None:
        """The masked address the link signs in as, or None if it is no longer valid."""
        ...
