"""The close policy's settings, shared by everything that applies or describes it (D-10).

What happens to each team's repository, live app and database after its event. E13.S1's close
reminders describe it to builders; E13.S2's close policy engine applies it. Both read
``ClosePolicySettings`` (``settings.py``), so what builders are told and what happens can't
drift apart. Until the engine exists, ``close_policy_enabled`` is off and the reminders only
promise what is true today.
"""

from pathcreators.close_policy.settings import ClosePolicySettings

__all__ = ["ClosePolicySettings"]
