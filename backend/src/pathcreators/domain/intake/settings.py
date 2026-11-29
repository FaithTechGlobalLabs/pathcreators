"""Settings for intake. Each is read from ``PATHCREATORS_<FIELD>`` (upper case).

===================================  ===========================================================
Environment variable                 Meaning
===================================  ===========================================================
``PATHCREATORS_INTAKE_DEVICES_FILE``  Path to a device matrix YAML (D-12) that replaces the one
                                      shipped in ``domain/intake/devices.yaml``. A relative
                                      path is resolved against the repository root, not the
                                      working directory (see ``devices.py``)
===================================  ===========================================================
"""

from __future__ import annotations

from pathcreators.settings import ModuleSettings


class IntakeSettings(ModuleSettings):
    intake_devices_file: str | None = None
