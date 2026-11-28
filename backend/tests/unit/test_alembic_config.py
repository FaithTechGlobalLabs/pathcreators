"""alembic.ini must work from any checkout and any virtualenv location."""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory, write_hooks

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


def test_post_write_hook_has_no_hard_coded_paths() -> None:
    text = ALEMBIC_INI.read_text()
    assert ".venv" not in text
    assert "/bin/" not in text


def test_post_write_hook_formats_a_revision(tmp_path: Path) -> None:
    hooks = ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).hooks
    revision = tmp_path / "rev.py"
    revision.write_text("x = (1,\n  2)\n")
    write_hooks._run_hooks(str(revision), hooks)
    assert revision.read_text() == "x = (1, 2)\n"
