"""role_grants.event_id -> events.id resolves in a process that only imports the users models
(the admin command), not just inside the API, which imports every model."""

from __future__ import annotations

import subprocess
import sys

CHECK = """
from pathcreators.domain.users.models import RoleGrant
(fk,) = RoleGrant.__table__.c.event_id.foreign_keys
print(fk.column.table.name, fk.ondelete)
"""


def test_the_event_foreign_key_resolves_without_the_api() -> None:
    result = subprocess.run(  # noqa: S603 - fixed code, this interpreter
        [sys.executable, "-c", CHECK], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ["events", "CASCADE"]
