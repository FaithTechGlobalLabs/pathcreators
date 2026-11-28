"""What an identity provider hands the user model (ADR-006)."""

from __future__ import annotations

import re
from dataclasses import dataclass

EMAIL_ISSUER = "pathcreators:email"
"""Issuer of identities proven by the email magic link or code."""

_EMAIL_SHAPE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s.]{2,}$")


@dataclass(frozen=True)
class VerifiedIdentity:
    """A person an identity provider vouches for. The session layer and the user model see
    only this, so another provider (Pathfinder OIDC, say) plugs in without changes."""

    issuer: str
    subject: str
    email: str
    email_verified: bool


class InvalidEmailError(ValueError):
    """The text does not look like an email address."""


def normalise_email(raw: str) -> str:
    """Trim and lower-case an address, and check it looks like one.

    Lower-casing the local part is technically lossy, but every provider we expect treats
    addresses case-insensitively, and it stops ``Maya@`` and ``maya@`` becoming two people.
    """
    email = raw.strip().lower()
    if len(email) > 254 or not _EMAIL_SHAPE.match(email):
        raise InvalidEmailError("That doesn't look like an email address")
    return email
