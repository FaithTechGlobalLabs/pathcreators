"""Registers token-network sightings with the AI gateway (E12.S3.T2), through the gateway's
middleware extension point (``pathcreators.gateway.app``: every ``gateway_middleware`` module
is installed by ``create_app``). Without a ``builder_token_pepper`` nothing is installed (the
gateway can't check tokens then either)."""

from __future__ import annotations

from fastapi import FastAPI

from pathcreators.alerts.sightings import install_token_sightings


def install(app: FastAPI) -> None:
    install_token_sightings(app)
