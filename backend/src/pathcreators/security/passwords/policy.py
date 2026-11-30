"""What a password must be (NIST SP 800-63B §3.1.1.2).

* At least 12 and at most 128 characters, after Unicode NFKC normalisation (so the same
  password typed on two keyboards is the same password). Spaces count; nothing is trimmed.
* Not the person's email address, or the part before the ``@``.
* Not on a small bundled list of the most common passwords (``common_passwords.txt``),
  compared without case, and not one character repeated.
* No composition rules (no "a digit and a symbol"), no expiry.

``check`` returns a plain sentence the web app shows under the field, or None.
"""

from __future__ import annotations

import unicodedata
from functools import cache
from importlib.resources import files

MIN_LENGTH = 12
MAX_LENGTH = 128

POLICY_SUMMARY = (
    f"At least {MIN_LENGTH} characters. A few words you'll remember work well. "
    "It can't be your email address or a very common password."
)


def normalise(password: str) -> str:
    """NFKC, as NIST asks, so the hash doesn't depend on how a character was typed."""
    return unicodedata.normalize("NFKC", password)


@cache
def common_passwords() -> frozenset[str]:
    text = files("pathcreators.security.passwords").joinpath("common_passwords.txt").read_text()
    return frozenset(
        line.strip().lower()
        for line in text.splitlines()
        if line.strip() and not line.startswith("#")
    )


def check(password: str, *, email: str | None = None) -> str | None:
    """Why ``password`` can't be used, in plain words, or None if it's fine."""
    value = normalise(password)
    if len(value) < MIN_LENGTH:
        return f"Use at least {MIN_LENGTH} characters. A few words you'll remember work well."
    if len(value) > MAX_LENGTH:
        return f"Use {MAX_LENGTH} characters or fewer."
    folded = value.casefold()
    if email:
        address = email.strip().casefold()
        if folded in {address, address.split("@", 1)[0]}:
            return "Don't use your email address as your password."
    if folded in common_passwords() or len(set(folded)) == 1:
        return "That password is too easy to guess. Try a few words you'll remember."
    return None
