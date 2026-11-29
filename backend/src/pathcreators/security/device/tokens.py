"""Random values for the device flow and the keyed hashes we store instead of them.

* **Builder token:** ``pcb_`` + 256 bits from the OS CSPRNG (URL-safe base64). The prefix lets
  secret scanners and people recognise one; it carries no information.
* **Device code:** 256 bits; only Creator ever sees it.
* **User code:** 8 letters from the RFC 8628 §6.1 alphabet (20 consonants, no vowels, so no
  words), shown as ``WDJB-MJHT``. About 34.5 bits, valid for 10 minutes, only usable by a
  signed-in person, and look-ups are rate limited.

All three are stored as HMAC-SHA-256 keyed with ``builder_token_pepper``, separated by
purpose so one kind of hash can never match another.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets

TOKEN_PREFIX = "pcb_"  # noqa: S105 - a public prefix
TOKEN_RANDOM_LENGTH = 43  # token_urlsafe(32)
TOKEN_LENGTH = len(TOKEN_PREFIX) + TOKEN_RANDOM_LENGTH
_TOKEN_SHAPE = re.compile(rf"^{TOKEN_PREFIX}[A-Za-z0-9_-]{{{TOKEN_RANDOM_LENGTH}}}$")

USER_CODE_ALPHABET = "BCDFGHJKLMNPQRSTVWXZ"
USER_CODE_LENGTH = 8


def new_builder_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def looks_like_builder_token(value: str) -> bool:
    """Cheap shape check before any hashing. The shape is public, so this leaks nothing."""
    return len(value) == TOKEN_LENGTH and _TOKEN_SHAPE.match(value) is not None


def new_device_code() -> str:
    return secrets.token_urlsafe(32)


def new_user_code() -> str:
    return "".join(secrets.choice(USER_CODE_ALPHABET) for _ in range(USER_CODE_LENGTH))


def normalise_user_code(value: str) -> str | None:
    """What a person typed (any case, with or without the dash or spaces) as the canonical
    8 letters, or ``None`` if it can't be a user code."""
    letters = "".join(c for c in value.upper() if c not in "- \t")
    if len(letters) != USER_CODE_LENGTH or any(c not in USER_CODE_ALPHABET for c in letters):
        return None
    return letters


def display_user_code(code: str) -> str:
    return f"{code[:4]}-{code[4:]}"


def keyed_hash(pepper: bytes, purpose: str, value: str) -> bytes:
    return hmac.new(pepper, f"{purpose}\x00{value}".encode(), hashlib.sha256).digest()


def token_digest(pepper: bytes, token: str) -> bytes:
    return keyed_hash(pepper, "builder-token", token)


def device_code_digest(pepper: bytes, device_code: str) -> bytes:
    return keyed_hash(pepper, "device-code", device_code)


def user_code_digest(pepper: bytes, user_code: str) -> bytes:
    return keyed_hash(pepper, "user-code", user_code)


def network_ref(pepper: bytes, ip: str) -> str:
    """A non-reversible tag for the network a request came from, so the approval page can
    say "started from a different network" without storing an IP address."""
    return keyed_hash(pepper, "network", ip).hex()[:32]
