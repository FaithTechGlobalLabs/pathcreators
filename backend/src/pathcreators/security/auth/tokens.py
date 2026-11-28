"""Random tokens and the hashes we store instead of them."""

from __future__ import annotations

import hashlib
import hmac
import secrets

CODE_DIGITS = 6


def new_link_token() -> str:
    """256 bits from the OS CSPRNG, URL-safe (ADR-006 asks for at least 128)."""
    return secrets.token_urlsafe(32)


def new_code() -> str:
    """A 6-digit one-time code from the OS CSPRNG."""
    return f"{secrets.randbelow(10**CODE_DIGITS):0{CODE_DIGITS}d}"


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def keyed_hash(key: bytes, purpose: str, value: str) -> bytes:
    """HMAC-SHA-256 of ``value``, separated by ``purpose`` so one hash never matches another
    kind (a code hash can never be used as a link hash)."""
    return hmac.new(key, f"{purpose}\x00{value}".encode(), hashlib.sha256).digest()


def session_hash(token: str) -> bytes:
    """Session tokens are 256-bit random values, so a plain SHA-256 is enough at rest."""
    return hashlib.sha256(token.encode()).digest()


def email_ref(key: bytes, email: str) -> str:
    """A short, stable, non-reversible reference to an address for logs and rate-limit keys."""
    return keyed_hash(key, "email-ref", email).hex()[:16]
