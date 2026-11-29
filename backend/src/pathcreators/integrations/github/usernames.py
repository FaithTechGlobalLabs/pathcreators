"""What a GitHub username looks like, checked before anything is sent to GitHub.

GitHub logins are 1 to 39 characters: letters, digits and hyphens, starting with a letter or
digit. New accounts also can't end with a hyphen or have two hyphens in a row, but some old
accounts do, so those two rules are left to GitHub itself: a name we reject here can never
exist, while a name we accept is only a candidate until GitHub confirms it.

People paste their username in many shapes, so ``clean_username`` also accepts ``@name`` and
a profile address (``https://github.com/name``).
"""

from __future__ import annotations

import re

MAX_LENGTH = 39
_LOGIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}")
_PROFILE = re.compile(r"(?:https?://)?(?:www\.)?github\.com/([^/?#\s]+)/?(?:[?#].*)?", re.I)


def is_valid_login(login: str) -> bool:
    """True if ``login`` could be a GitHub username (it may still not exist)."""
    return _LOGIN.fullmatch(login) is not None


def clean_username(raw: str) -> str:
    """The bare username from what someone typed: trimmed, without ``@`` or the profile
    address around it. Doesn't check it; see ``is_valid_login``."""
    text = raw.strip()
    profile = _PROFILE.fullmatch(text)
    if profile:
        text = profile.group(1)
    return text.removeprefix("@").strip()
