"""Password sign-in limits (the settings extension point). Environment variables
``PATHCREATORS_<FIELD>``; the window is the sign-in one (``auth_rate_limit_window_seconds``).

Sized like the email sign-in limits (ADR-006, E14.S6 R-14): the per-IP ceiling lets a whole
venue behind one NAT address sign in at kickoff; guessing is capped per address.
"""

from __future__ import annotations

from pydantic import Field

from pathcreators.settings import ModuleSettings


class PasswordSettings(ModuleSettings):
    auth_password_limit_per_email_ip: int = Field(default=10, ge=1)
    """Password tries for one address from one IP per window: your own typos stay yours."""
    auth_password_limit_per_email: int = Field(default=30, ge=1)
    """Password tries for one address from anywhere per window: caps guessing spread over
    many IPs. The email link still signs the owner in if someone uses these up."""
    auth_password_limit_per_ip: int = Field(default=3000, ge=1)
    """Password tries and invite-link uses per IP per window. A ceiling for one venue NAT
    (R-14), not the guessing limit (that is per address, above)."""
