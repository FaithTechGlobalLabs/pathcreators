"""Access checks for the gateways (zone gateway-core, GW-01, GW-02).

``pipeline.py`` defines the pipeline (token → builder → team approved → event window) and the
lookup protocols each step needs. ``directory.py`` answers the builder and team steps from
team membership (E04.S3); ``gateway/window`` the window step. Builder tokens are
checked by E06.S1's verifier (``security/device/lookup.py``). ``stub.py`` holds the
fail-closed fallback and the test double.
"""

from pathcreators.gateway.access.pipeline import (
    MESSAGES,
    AccessDenied,
    AccessGrant,
    AccessPipeline,
    AccessStep,
    BuilderDirectory,
    BuilderStatus,
    Caller,
    DenialKind,
    EventWindow,
    EventWindowSource,
    TeamDirectory,
    TeamStatus,
    TokenClaims,
    TokenVerifier,
    standard_pipeline,
)

__all__ = [
    "MESSAGES",
    "AccessDenied",
    "AccessGrant",
    "AccessPipeline",
    "AccessStep",
    "BuilderDirectory",
    "BuilderStatus",
    "Caller",
    "DenialKind",
    "EventWindow",
    "EventWindowSource",
    "TeamDirectory",
    "TeamStatus",
    "TokenClaims",
    "TokenVerifier",
    "standard_pipeline",
]
