"""Fail when the Alembic history has more than one head.

Parallel stories each add a migration; the merge queue re-points ``down_revision`` to the
current head on rebase. If that is missed, two heads appear and ``alembic upgrade head``
breaks. ``just db-check-heads`` (and CI, E01.S2) run this check.

    python -m pathcreators.devtools.migrations
"""

from __future__ import annotations

import sys
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND_DIR = Path(__file__).resolve().parents[3]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"


def alembic_config(ini_path: Path = ALEMBIC_INI) -> Config:
    return Config(str(ini_path))


def heads(config: Config | None = None) -> list[str]:
    script = ScriptDirectory.from_config(config or alembic_config())
    return sorted(script.get_heads())


def main() -> int:
    found = heads()
    if len(found) == 1:
        print(f"Alembic: one head ({found[0]}).")
        return 0
    if not found:
        print("Alembic: no migrations found.", file=sys.stderr)
        return 1
    print(
        f"Alembic: {len(found)} heads ({', '.join(found)}). Re-point the newest migration's "
        "down_revision to the current head on main.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
