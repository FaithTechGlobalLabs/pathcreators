"""The close policy's settings, shared by everything that applies or describes it (D-10).

What happens to each team's repository, live app and database after its event. E13.S1's close
reminders describe it to builders; E13.S2's close policy engine applies it. Both read
``ClosePolicySettings`` (``settings.py``), so what builders are told and what happens can't
drift apart. ``close_policy_enabled`` is on: the engine applies the policy and the reminders
describe it.
"""

from pathcreators.close_policy.settings import ClosePolicySettings

__all__ = ["ClosePolicySettings"]
