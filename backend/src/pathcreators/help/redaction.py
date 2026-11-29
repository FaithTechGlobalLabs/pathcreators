"""The server's own check of what a member sends with a help request (INS-10, NFR-12).

Creator's doctor never prints a token (E06.S5), but the report crosses a trust boundary here:
it comes from a computer we don't control, and a member can paste anything into a message. So
the server never trusts it:

* **Size first.** The raw report is refused above ``help_doctor_report_max_bytes`` before it
  is parsed (``DoctorReportTooLargeError``).
* **Shape.** Only the fields ``creator doctor --json`` writes are kept (``DoctorReport``):
  unknown keys are dropped, over-long texts and too many checks are refused, and a status that
  isn't one Creator uses is refused.
* **Secrets.** Anything that looks like a token, key, password assignment, private key or URL
  credential, and the builder token that sent the request, is replaced with ``[removed]`` in
  every text, the message included (``scrub``). Texts are cut to length only afterwards
  (``cap``), so a cut never hides a secret from the rules, and cut again after scrubbing, so
  ``[removed]`` never pushes a text past its column. The number removed is stored and audited;
  what was removed never is, anywhere.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

REMOVED = "[removed]"
MAX_CHECKS = 60
CHECK_TEXT_MAX = 1000

# Things that are secrets wherever they appear, anchored on a vendor prefix or a structure so
# ordinary words are never touched. Most must not follow a letter or digit (``pcb_`` after an
# underscore still counts: ``creds_pcb_…``). Creator applies the same rules before sending
# (``cli/cmd/doctor_send.go``); both pass ``cli/cmd/testdata/secret_vectors.json``.
_NOT_AFTER_ALNUM = r"(?<![A-Za-z0-9])"
_SHAPES: tuple[str, ...] = (
    # PathCreators builder tokens.
    r"pcb_[A-Za-z0-9_\-]{16,}",
    # Anthropic (sk-ant-…), OpenAI-style and other "sk-" keys.
    r"sk-[A-Za-z0-9_\-]{16,}",
    # Stripe secret and restricted keys.
    r"(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{10,}",
    # DigitalOcean personal, OAuth and refresh tokens.
    r"do[opr]_v1_[A-Za-z0-9]{20,}",
    # GitLab personal access tokens.
    r"glpat-[A-Za-z0-9_\-]{20,}",
    # Google API keys.
    r"AIza[0-9A-Za-z_\-]{35}",
    # GitHub: classic, OAuth, user-to-server, server-to-server, refresh; fine-grained.
    r"(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})",
    # Hugging Face and npm tokens.
    r"hf_[A-Za-z0-9]{30,}",
    r"npm_[A-Za-z0-9]{30,}",
    # AWS access key ids.
    r"(?:AKIA|ASIA)[0-9A-Z]{16,}",
    # Slack tokens and incoming-webhook URLs.
    r"xox[aboprs]-[A-Za-z0-9\-]{10,}",
    r"https://hooks\.slack\.com/(?:services|workflows|triggers)/[A-Za-z0-9/_\-]+",
    # JSON Web Tokens, signed or not (an unsigned one ends with the dot).
    r"eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]*",
    # HTTP credentials: "Bearer <token>", "Basic <base64>".
    r"(?i:bearer|basic)\s+[A-Za-z0-9._~+/\-]{12,}=*",
)
_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    *(re.compile(_NOT_AFTER_ALNUM + shape) for shape in _SHAPES),
    # PEM and PGP private keys: the whole block, or what is left of one.
    re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----.*?"
        r"(?:-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|$)",
        re.DOTALL,
    ),
)
# Credentials in a URL: everything between "://" and the last "@" of the address, whatever the
# password holds ("/", "@", ":"...). Only when it has a "user:password" colon, so a path such as
# https://medium.com/@maya is left alone.
_URL_USERINFO = re.compile(r"://(\S*)@")
# key=value, key: value, "key": "value", key='value', where a word of the key names a secret.
# Only the value goes, at any length (digits too). "tokens: 120000" and "MAX_TOKENS=8" stay.
_KEY_WORDS = (
    r"password|passwd|pass|pwd|secret|token|api[_\-]?key|apikey|access[_\-]?key|"
    r"private[_\-]?key|credentials?|client[_\-]secret"
)
_ASSIGNMENT = re.compile(
    r"(?<![A-Za-z0-9_\-.])"
    r"(?P<key>(?:[A-Za-z0-9]+[_\-.])*(?:" + _KEY_WORDS + r")(?:[_\-.][A-Za-z0-9]+)*)"
    r"(?P<sep>[\"']?\s*[:=]\s*)"
    r"(?:\"(?P<dq>[^\"]*)\"|'(?P<sq>[^']*)'|(?P<bare>[^\s\"',;&]+))",
    re.IGNORECASE,
)


@dataclass
class Scrubbed:
    text: str
    removed: int


def scrub(text: str, *, literals: Sequence[str] = ()) -> Scrubbed:
    """``text`` with anything that looks like a secret replaced by ``[removed]``.

    ``literals`` are known secrets to remove wherever they appear, whatever their shape: the
    builder token that sent the request, say.
    """
    removed = 0

    for literal in literals:
        if literal and literal in text:
            removed += text.count(literal)
            text = text.replace(literal, REMOVED)

    def count(_: re.Match[str]) -> str:
        nonlocal removed
        removed += 1
        return REMOVED

    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(count, text)

    def userinfo(match: re.Match[str]) -> str:
        nonlocal removed
        if ":" not in match.group(1) or match.group(1) == REMOVED:
            return match.group(0)
        removed += 1
        return f"://{REMOVED}@"

    text = _URL_USERINFO.sub(userinfo, text)

    def keep_key(match: re.Match[str]) -> str:
        nonlocal removed
        value = match.group("dq") or match.group("sq") or match.group("bare") or ""
        if value in ("", REMOVED):
            return match.group(0)
        removed += 1
        quote = (
            '"' if match.group("dq") is not None else "'" if match.group("sq") is not None else ""
        )
        return f"{match.group('key')}{match.group('sep')}{quote}{REMOVED}{quote}"

    text = _ASSIGNMENT.sub(keep_key, text)
    return Scrubbed(text, removed)


def cap(value: str, limit: int) -> str:
    """At most ``limit`` characters, with an ellipsis when cut. Always after ``scrub``, so a
    secret is never cut into a shape the rules no longer recognise."""
    return value if len(value) <= limit else value[: limit - 1] + "…"


def scrub_and_cap(text: str, limit: int, *, literals: Sequence[str] = ()) -> Scrubbed:
    result = scrub(text, literals=literals)
    return Scrubbed(cap(result.text, limit), result.removed)


class DoctorCheck(BaseModel):
    """One line of the doctor report, as ``framework.CheckResult`` writes it."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    id: str = Field(min_length=1, max_length=40, pattern=r"^[a-z0-9][a-z0-9_.\-]*$")
    title: str = Field(default="", max_length=CHECK_TEXT_MAX * 4)
    status: Literal["skip", "ok", "warn", "fail"]
    message: str = Field(default="", max_length=CHECK_TEXT_MAX * 4)
    fix: str = Field(default="", max_length=CHECK_TEXT_MAX * 4)


class DoctorReport(BaseModel):
    """``creator doctor --json``: which Creator made it, the overall result, each check."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    creator_version: str = Field(default="", max_length=64)
    overall: Literal["ok", "warn", "fail"]
    checks: list[DoctorCheck] = Field(default_factory=list, max_length=MAX_CHECKS)


class DoctorReportError(ValueError):
    """The report isn't one Creator's doctor would write. ``message`` is for the member."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class DoctorReportTooLargeError(DoctorReportError):
    pass


@dataclass
class CleanReport:
    report: dict[str, Any]
    removed: int
    size: int


def clean_doctor_report(raw: Any, *, max_bytes: int, literals: Sequence[str] = ()) -> CleanReport:
    """Check size, then shape, then remove secrets, then cut long texts. Raises
    ``DoctorReportError``."""
    try:
        encoded = json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode()
    except (TypeError, ValueError):
        raise DoctorReportError("The doctor report isn't valid JSON.") from None
    if len(encoded) > max_bytes:
        raise DoctorReportTooLargeError(
            f"The doctor report is too big ({len(encoded) // 1000} KB; the limit is "
            f"{max_bytes // 1000} KB). Send the request without it and describe the problem."
        )
    try:
        report = DoctorReport.model_validate(raw)
    except ValidationError:
        raise DoctorReportError(
            "The doctor report doesn't look like one from `creator doctor --json`. Update "
            "Creator and try again, or send the request without it."
        ) from None
    removed = 0

    def clean(text: str, limit: int = CHECK_TEXT_MAX) -> str:
        nonlocal removed
        result = scrub_and_cap(text, limit, literals=literals)
        removed += result.removed
        return result.text

    checks: list[dict[str, str]] = []
    for check in report.checks:
        item = {
            "id": check.id,
            "title": clean(check.title),
            "status": check.status,
            "message": clean(check.message),
        }
        if check.fix:  # as Creator writes it: no "fix" when there is nothing to fix
            item["fix"] = clean(check.fix)
        checks.append(item)
    cleaned = {
        "creator_version": clean(report.creator_version, 64),
        "overall": report.overall,
        "checks": checks,
    }
    return CleanReport(cleaned, removed, len(encoded))
