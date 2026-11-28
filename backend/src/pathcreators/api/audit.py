"""The audit log read API: the routes live with the feature in ``pathcreators.domain.audit``."""

from pathcreators.domain.audit.router import router

__all__ = ["router"]
