"""Personal data handled responsibly (E14.S5, NFR-11): retention, export and account deletion.

* ``retention.py`` + ``personal_data.py``: retention policies, run hourly by the worker's
  ``privacy.retention`` job (``jobs.py``). Periods in ``settings.py``.
* ``export.py``: a member's personal data as one JSON document.
* ``erasure.py``: account deletion, with its guards, and the audit log's pseudonymisation.
* ``registry.py``: the extension point other features use to add a retention policy, an
  export section or an erase step (``<feature>/personal_data.py``).
* API: ``pathcreators/api/privacy.py``. Admin command: ``python -m pathcreators.privacy``.

See ``README.md``.
"""

from pathcreators.privacy.registry import (
    PersonalDataSource,
    RetentionPolicy,
    load_personal_data,
    personal_data_source,
    retention_policy,
)

__all__ = [
    "PersonalDataSource",
    "RetentionPolicy",
    "load_personal_data",
    "personal_data_source",
    "retention_policy",
]
