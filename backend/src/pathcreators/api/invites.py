"""Invite links and password sign-in (X-8): the routes live with the features in
``pathcreators.security.invites`` and ``pathcreators.security.passwords``."""

from fastapi import APIRouter

from pathcreators.security.invites.router import admin_router, public_router
from pathcreators.security.passwords.router import router as password_router

router = APIRouter()
router.include_router(admin_router)
router.include_router(public_router)
router.include_router(password_router)

__all__ = ["router"]
