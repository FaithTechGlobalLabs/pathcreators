"""Intake rules that need no database: the device matrix, completeness, cleaning answers."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from pathcreators.domain.intake.devices import (
    SHIPPED_MATRIX,
    DeviceMatrixError,
    Support,
    load_matrix,
    parse_matrix,
    resolve_matrix_path,
)
from pathcreators.domain.intake.models import Intake
from pathcreators.domain.intake.service import (
    IntakeError,
    IntakeStatus,
    check_changes,
    clean_text,
    missing_answers,
    status_of,
)
from pathcreators.settings import find_repo_root

MATRIX = load_matrix(SHIPPED_MATRIX)


def _intake(**kw: object) -> Intake:
    values: dict[str, object] = {
        "membership_id": uuid.uuid4(),
        "skill_level": None,
        "roles": [],
        "device_os": None,
        "needs": None,
        "github_username": None,
        "github_user_id": None,
        "github_verified": False,
        **kw,
    }
    return Intake(**values)


def test_the_shipped_matrix_follows_d12() -> None:
    matrix = load_matrix(SHIPPED_MATRIX)
    support = {o.id: o.support for o in matrix.options}
    # D-12: macOS 13+, Windows 10/11, Ubuntu 22.04+ are supported...
    for supported in ("macos-13-plus", "windows-10-11", "ubuntu-22-plus"):
        assert support[supported] == Support.SUPPORTED
    # ...Chromebooks and tablets aren't, and older systems aren't either.
    for unsupported in ("chromebook", "tablet", "macos-12-or-older", "windows-8-or-older"):
        assert support[unsupported] == Support.UNSUPPORTED
    # Every option that isn't supported tells the member what to do next.
    for option in matrix.options:
        if option.support != Support.SUPPORTED:
            assert option.message
            assert len(option.message) <= 600


@pytest.mark.parametrize(
    ("yaml_text", "problem"),
    [
        ("options: [", "isn't valid YAML"),
        ("options: []", "options"),
        (
            "options:\n  - {id: a, label: A, family: macos, support: unsupported}",
            "needs a message",
        ),
        (
            "options:\n  - {id: a, label: A, family: macos, support: supported}\n"
            "  - {id: a, label: B, family: macos, support: supported}",
            "used twice",
        ),
        ("options:\n  - {id: Bad Id, label: A, family: macos, support: supported}", "lower case"),
        ("options:\n  - {id: a, label: A, family: amiga, support: supported}", "family"),
        ("options:\n  - {id: a, label: A, family: macos, support: maybe}", "support"),
        ("options:\n  - {id: a, label: A, family: macos, support: supported, x: 1}", "x"),
    ],
)
def test_a_broken_matrix_says_what_is_wrong(yaml_text: str, problem: str) -> None:
    with pytest.raises(DeviceMatrixError, match=problem):
        parse_matrix(yaml_text, "devices.yaml")


def test_a_missing_matrix_file_says_so(tmp_path: Path) -> None:
    with pytest.raises(DeviceMatrixError, match="Can't read the device matrix"):
        load_matrix(tmp_path / "nope.yaml")


def test_required_answers_depend_on_being_a_builder() -> None:
    assert missing_answers(None, is_builder=False, matrix=MATRIX) == ["skill_level", "roles"]
    assert missing_answers(None, is_builder=True, matrix=MATRIX) == [
        "skill_level",
        "roles",
        "device_os",
        "github_username",
    ]
    answered = _intake(skill_level="never_built", roles=["design"])
    assert missing_answers(answered, is_builder=False, matrix=MATRIX) == []
    assert missing_answers(answered, is_builder=True, matrix=MATRIX) == [
        "device_os",
        "github_username",
    ]
    # Support needs are optional.
    assert status_of(
        _intake(skill_level="experienced", roles=["other"]), is_builder=False, matrix=MATRIX
    ) == (IntakeStatus.COMPLETE)


def test_status_moves_from_not_started_to_complete() -> None:
    assert status_of(None, is_builder=True, matrix=MATRIX) == IntakeStatus.NOT_STARTED
    assert status_of(_intake(), is_builder=True, matrix=MATRIX) == IntakeStatus.NOT_STARTED
    assert status_of(_intake(needs="Step-free access"), is_builder=True, matrix=MATRIX) == (
        IntakeStatus.IN_PROGRESS
    )
    full = _intake(
        skill_level="some_experience",
        roles=["front_end"],
        device_os="chromebook",
        github_username="maya-builds",
        github_user_id=42,
        github_verified=True,
    )
    # An unsupported device still completes the intake: the answer is what organisers need.
    assert status_of(full, is_builder=True, matrix=MATRIX) == IntakeStatus.COMPLETE


def test_changes_are_normalised() -> None:
    matrix = load_matrix(SHIPPED_MATRIX)
    clean = check_changes(
        {"roles": ["other", "design", "design"], "needs": "  Quiet room \u0007please\r\n"},
        matrix,
    )
    assert clean == {"roles": ["design", "other"], "needs": "Quiet room please"}
    assert check_changes({"device_os": None, "skill_level": None}, matrix) == {
        "device_os": None,
        "skill_level": None,
    }
    with pytest.raises(IntakeError) as info:
        check_changes({"device_os": "toaster"}, matrix)
    assert info.value.code == "unknown_device"
    assert info.value.extra == {"field": "device_os"}


def test_clean_text_keeps_line_breaks() -> None:
    assert clean_text(" a\nb\tc ") == "a\nb\tc"
    assert clean_text("   ") is None
    assert clean_text(None) is None


def test_clean_text_strips_only_control_characters() -> None:
    # Zero-width joiner (emoji sequences, Arabic shaping), RTL and LTR marks are kept.
    family = "\U0001f469\u200d\U0001f467"
    rtl = "\u200f\u0645\u0633\u0627\u0639\u062f\u0629\u200e"  # RLM, an Arabic word, LRM
    assert clean_text(family) == family
    assert clean_text(rtl) == rtl
    # C0 and C1 controls go, without leaving spaces behind.
    assert clean_text("a\u0000b\u001bc\u0085d\u007f") == "abcd"


def test_a_device_that_left_the_matrix_counts_as_missing() -> None:
    retired = _intake(skill_level="experienced", roles=["design"], device_os="retired-laptop")
    assert missing_answers(retired, is_builder=True, matrix=MATRIX) == [
        "device_os",
        "github_username",
    ]
    # Even for a participant, who must then pick again or skip (which clears it).
    assert missing_answers(retired, is_builder=False, matrix=MATRIX) == ["device_os"]
    assert status_of(retired, is_builder=False, matrix=MATRIX) == IntakeStatus.IN_PROGRESS
    current = _intake(skill_level="experienced", roles=["design"], device_os="chromebook")
    assert missing_answers(current, is_builder=False, matrix=MATRIX) == []


def test_relative_matrix_paths_resolve_against_the_repository_not_the_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert resolve_matrix_path(None) == SHIPPED_MATRIX
    assert resolve_matrix_path("/etc/pc/devices.yaml") == Path("/etc/pc/devices.yaml")
    assert resolve_matrix_path("config/devices.yaml", base=Path("/repo")) == Path(
        "/repo/config/devices.yaml"
    )
    # From this checkout, the repository root is found from the code, not from the cwd.
    resolved = resolve_matrix_path("config/devices.yaml")
    assert resolved.parent.parent == find_repo_root(Path(__file__))
    assert tmp_path not in resolved.parents


def test_a_relative_matrix_path_without_a_checkout_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pathcreators.domain.intake import devices

    monkeypatch.setattr(devices, "find_repo_root", lambda start=None: None)
    with pytest.raises(DeviceMatrixError, match="Use an absolute path"):
        resolve_matrix_path("devices.yaml")


def test_a_broken_matrix_stops_the_api_from_starting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from asgi_lifespan import LifespanManager

    from pathcreators.app import create_app
    from pathcreators.settings import get_settings

    broken = tmp_path / "devices.yaml"
    broken.write_text("options:\n  - {id: a, label: A, family: macos, support: maybe}\n")
    monkeypatch.setenv("PATHCREATORS_INTAKE_DEVICES_FILE", str(broken))
    get_settings.cache_clear()
    load_matrix.cache_clear()

    async def start() -> None:
        async with LifespanManager(create_app()):
            pass  # pragma: no cover - start-up must fail

    try:
        with pytest.raises(DeviceMatrixError, match="support"):
            asyncio.run(start())
    finally:
        monkeypatch.delenv("PATHCREATORS_INTAKE_DEVICES_FILE")
        get_settings.cache_clear()
        load_matrix.cache_clear()
