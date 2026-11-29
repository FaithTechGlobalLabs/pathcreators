"""Help requests in the personal-data extension point (E14.S5, NFR-11): a retention policy and
an export section. The functions are in ``retention.py``; ``load_personal_data()`` imports this
module. Account deletion needs no erase step: ``help_requests.raised_by_user_id`` is
``ON DELETE CASCADE`` and ``handled_by_user_id`` is ``SET NULL``.
"""

from __future__ import annotations

from pathcreators.help.retention import (
    DESCRIPTION,
    POLICY,
    delete_expired_help_requests,
    export_help_requests,
)
from pathcreators.privacy import personal_data_source, retention_policy

retention_policy(POLICY, description=DESCRIPTION)(delete_expired_help_requests)
personal_data_source("help_requests", export=export_help_requests)
