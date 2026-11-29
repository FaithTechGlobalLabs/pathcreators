"""The server's check of what a member sends with a help request (E11.S2, INS-10): secrets are
removed wherever they appear (the shared vectors Creator's tests read too), ordinary words are
left alone, texts are cut only after scrubbing, and only a doctor report's own shape is kept.
Every secret-shaped value is made at run time."""

from __future__ import annotations

import json
import re
import secrets
import string
from pathlib import Path
from typing import Any

import pytest

from pathcreators.help.redaction import (
    DoctorReportError,
    DoctorReportTooLargeError,
    clean_doctor_report,
    scrub,
    scrub_and_cap,
)

VECTORS_FILE = Path(__file__).resolve().parents[3] / "cli/cmd/testdata/secret_vectors.json"
VECTORS: dict[str, Any] = json.loads(VECTORS_FILE.read_text())
_ALPHABETS = {
    "alnum": string.ascii_letters + string.digits,
    "hex": "0123456789abcdef",
    "b64url": string.ascii_letters + string.digits + "-_",
    "digits": string.digits,
    "upper": string.ascii_uppercase + string.digits,
}
_PLACEHOLDER = re.compile(r"\{(alnum|hex|b64url|digits|upper):(\d+)\}")


def build(parts: list[str]) -> str:
    """A vector's value: its parts joined, each {kind:N} replaced by N random characters."""

    def fill(match: re.Match[str]) -> str:
        alphabet = _ALPHABETS[match.group(1)]
        return "".join(secrets.choice(alphabet) for _ in range(int(match.group(2))))

    return "".join(_PLACEHOLDER.sub(fill, part) for part in parts)


@pytest.mark.parametrize("vector", VECTORS["scrub"], ids=lambda v: v["name"])
def test_shared_vectors_are_scrubbed(vector: dict[str, Any]) -> None:
    value = build(vector["value"])
    text = vector["context"].replace("{secret}", value)
    result = scrub(text, literals=[value] if vector.get("literal") else [])
    assert result.text == vector["expect"]
    assert value not in result.text
    assert result.removed >= 1


@pytest.mark.parametrize("text", VECTORS["keep"])
def test_shared_vectors_keep_ordinary_text(text: str) -> None:
    result = scrub(text)
    assert (result.text, result.removed) == (text, 0)


def test_scrubbing_comes_before_cutting() -> None:
    # A token straddling the cut: cut first and its tail would survive as text the rules
    # no longer recognise; scrubbed first, nothing of it is left.
    token = build(["pcb", "_", "{b64url:43}"])
    text = "x" * 979 + " " + token
    result = scrub_and_cap(text, 1000)
    assert token[:10] not in result.text
    assert len(result.text) <= 1000


def test_scrubbing_never_pushes_a_text_past_its_limit() -> None:
    dense = " ".join(f"pwd={i % 10}" for i in range(400))[:2000]
    result = scrub_and_cap(dense, 2000)
    assert result.removed > 300
    assert len(scrub(dense).text) > 2000  # "[removed]" is longer than what it replaced
    assert len(result.text) <= 2000


def _report(**extra: object) -> dict[str, object]:
    return {
        "creator_version": "1.2.3",
        "overall": "warn",
        "checks": [
            {"id": "signin", "title": "Sign-in", "status": "ok", "message": "Signed in."},
            {"id": "quota", "title": "Quota", "status": "warn", "message": "85%", "fix": "Ask."},
        ],
        **extra,
    }


def test_a_report_keeps_only_its_own_shape() -> None:
    clean = clean_doctor_report(_report(hostname="laptop", env={"HOME": "/x"}), max_bytes=10_000)
    assert clean.report == {
        "creator_version": "1.2.3",
        "overall": "warn",
        "checks": [
            {"id": "signin", "title": "Sign-in", "status": "ok", "message": "Signed in."},
            {"id": "quota", "title": "Quota", "status": "warn", "message": "85%", "fix": "Ask."},
        ],
    }
    assert clean.removed == 0


def test_long_texts_are_cut() -> None:
    report = _report()
    report["checks"] = [{"id": "x", "status": "fail", "message": "y" * 3000}]
    [check] = clean_doctor_report(report, max_bytes=10_000).report["checks"]
    assert len(check["message"]) == 1000
    assert check["message"].endswith("…")


@pytest.mark.parametrize(
    "broken",
    [
        {"overall": "fine", "checks": []},
        {"checks": []},
        {"overall": "ok", "checks": [{"id": "UPPER", "status": "ok"}]},
        {"overall": "ok", "checks": [{"id": "x", "status": "maybe"}]},
        {"overall": "ok", "checks": [{"id": "x", "status": "ok", "message": "y" * 5000}]},
        ["not", "an", "object"],
    ],
)
def test_reports_of_another_shape_are_refused(broken: object) -> None:
    with pytest.raises(DoctorReportError) as raised:
        clean_doctor_report(broken, max_bytes=10_000)
    assert not isinstance(raised.value, DoctorReportTooLargeError)


def test_size_is_checked_before_shape() -> None:
    with pytest.raises(DoctorReportTooLargeError, match="too big"):
        clean_doctor_report({"junk": "x" * 5000}, max_bytes=1000)


def test_the_presenting_token_goes_from_the_report_too() -> None:
    token = build(["{b64url:30}"])  # any shape: removed because it is the token that sent it
    report = _report()
    report["checks"] = [{"id": "x", "status": "warn", "message": f"saw {token}", "fix": token}]
    clean = clean_doctor_report(report, max_bytes=10_000, literals=[token])
    assert token not in json.dumps(clean.report)
    assert clean.removed == 2
