"""Verify the identity token a GitHub Actions run sends with its deploy report (ADR-014).

The template's workflow asks GitHub for an OpenID Connect token (``permissions: id-token:
write``) with our audience and sends it as ``Authorization: Bearer``. GitHub signs it, and it
names the repository (by its numeric id, which can't be renamed), the commit, the branch and
the run. So the report needs no stored secret, and a run can only ever report about its own
repository.

Checks: an RS256 signature from one of the issuer's published keys; ``iss``, ``aud``, ``exp``,
``iat`` and ``nbf`` (60 s leeway); the claims we use are present; the branch is the deploy
branch. Which team the repository belongs to is the service's question, not this module's.

Also: the run is of the deploy workflow file on the deploy branch (``job_workflow_ref``) and
was started by a push or **Run workflow** (``event_name``). The token's ``jti`` and expiry are
returned so the service can refuse a replayed token.

Keys are fetched over HTTPS and cached (``deployments_oidc_keys_cache_seconds``). A token with
an unknown key id fetches them again (GitHub rotates keys), but never more than once every
``deployments_oidc_keys_min_refresh_seconds``, so forged key ids can't make us hammer GitHub. A
failed fetch backs off (5 s doubling to 5 min by default); meanwhile the keys we have are used,
and without any the report gets 503.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx2 as httpx
import jwt
import structlog

from pathcreators.deployments.settings import DeploymentSettings

log = structlog.get_logger(__name__)

LEEWAY_SECONDS = 60
REQUIRED_CLAIMS = (
    "exp",
    "iat",
    "iss",
    "aud",
    "jti",
    "repository",
    "repository_id",
    "sha",
    "ref",
    "run_id",
    "job_workflow_ref",
    "event_name",
)


class TokenError(Exception):
    """The token isn't a valid deploy token from GitHub for us. ``message`` is safe to show."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class KeysUnavailableError(Exception):
    """The issuer's keys couldn't be fetched (our problem or GitHub's, not the caller's)."""


@dataclass(frozen=True)
class RunIdentity:
    """Who is reporting: one run of one repository's workflow, as GitHub vouches for it."""

    repository_id: int
    repository: str
    """``owner/name`` at the time of the run (for the log link; may be renamed later)."""
    repository_owner: str
    sha: str
    ref: str
    run_id: int
    run_attempt: int
    actor: str | None
    jti: str
    """The token's own id: used once (the service records it until ``expires_at``)."""
    expires_at: datetime


KeyFetcher = Callable[[], Awaitable[dict[str, Any]]]


def http_key_fetcher(url: str, timeout: float) -> KeyFetcher:
    async def fetch() -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            response = await client.get(url, headers={"Accept": "application/json"})
            response.raise_for_status()
            body = response.json()
        if not isinstance(body, dict) or not isinstance(body.get("keys"), list):
            raise ValueError("not a JSON Web Key Set")
        return body

    return fetch


class RunTokenVerifier:
    def __init__(
        self,
        settings: DeploymentSettings,
        fetch_keys: KeyFetcher | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.settings = settings
        url = settings.deployments_oidc_jwks_url or (
            settings.deployments_oidc_issuer.rstrip("/") + "/.well-known/jwks"
        )
        self._fetch = fetch_keys or http_key_fetcher(url, settings.deployments_oidc_timeout_seconds)
        self._clock = clock
        self._keys: dict[str, jwt.PyJWK] = {}
        self._fetched_at: float | None = None
        self._attempted_at: float | None = None
        self._failed_until = 0.0
        self._backoff = 0.0
        self.fetches = 0
        self._lock = asyncio.Lock()

    async def _refresh(self, *, force: bool) -> None:
        s = self.settings
        async with self._lock:
            now = self._clock()
            age = None if self._fetched_at is None else now - self._fetched_at
            fresh = age is not None and age < s.deployments_oidc_keys_cache_seconds
            tried = self._attempted_at is not None and (
                now - self._attempted_at < s.deployments_oidc_keys_min_refresh_seconds
            )
            if (fresh and not force) or (force and tried):
                return
            if now < self._failed_until:  # backing off after a failure
                if self._keys:
                    return
                raise KeysUnavailableError
            self._attempted_at = now
            self.fetches += 1
            try:
                body = await self._fetch()
            except Exception as exc:
                self._backoff = min(
                    max(self._backoff * 2, s.deployments_oidc_keys_failure_backoff_seconds),
                    s.deployments_oidc_keys_failure_backoff_max_seconds,
                )
                self._failed_until = now + self._backoff
                log.warning(
                    "deployments.oidc_keys_unavailable",
                    error=type(exc).__name__,
                    retry_in_seconds=self._backoff,
                )
                if self._keys:  # keep using the keys we have
                    return
                raise KeysUnavailableError from None
            self._backoff = 0.0
            self._failed_until = 0.0
            keys: dict[str, jwt.PyJWK] = {}
            for entry in body["keys"]:
                try:
                    key = jwt.PyJWK(entry)
                except (jwt.PyJWKError, jwt.InvalidKeyError):
                    continue  # a key type we don't use
                if key.key_id:
                    keys[key.key_id] = key
            self._keys = keys
            self._fetched_at = now

    async def _key(self, kid: str) -> jwt.PyJWK:
        await self._refresh(force=False)
        if kid not in self._keys:
            await self._refresh(force=True)
        key = self._keys.get(kid)
        if key is None:
            raise TokenError("The token was signed with a key GitHub doesn't publish.")
        return key

    async def verify(self, token: str) -> RunIdentity:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise TokenError("That isn't a GitHub Actions identity token.") from None
        if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
            raise TokenError("That isn't a GitHub Actions identity token.")
        key = await self._key(header["kid"])
        s = self.settings
        try:
            claims = jwt.decode(
                token,
                key=key,
                algorithms=["RS256"],
                audience=s.deployments_oidc_audience,
                issuer=s.deployments_oidc_issuer,
                leeway=LEEWAY_SECONDS,
                options={"require": list(REQUIRED_CLAIMS)},
            )
        except jwt.ExpiredSignatureError:
            raise TokenError("The token has expired. Run the workflow again.") from None
        except jwt.InvalidAudienceError:
            raise TokenError("The token is for another service.") from None
        except jwt.PyJWTError:
            raise TokenError("The token isn't valid.") from None
        ref = str(claims["ref"])
        if ref != f"refs/heads/{s.deployments_branch}":
            raise TokenError(f"Only runs on the {s.deployments_branch} branch deploy.")
        workflow = f"{claims['repository']}/{s.deployments_workflow_path}@{ref}"
        if str(claims["job_workflow_ref"]) != workflow:
            raise TokenError(f"Only the {s.deployments_workflow_path} workflow reports deploys.")
        if str(claims["event_name"]) not in s.deployments_events:
            raise TokenError("Only a push or Run workflow reports a deploy.")
        try:
            return RunIdentity(
                repository_id=int(claims["repository_id"]),
                repository=str(claims["repository"]),
                repository_owner=str(claims.get("repository_owner") or "").lower(),
                sha=str(claims["sha"]),
                ref=ref,
                run_id=int(claims["run_id"]),
                run_attempt=int(claims.get("run_attempt") or 1),
                actor=str(claims["actor"])[:64] if claims.get("actor") else None,
                jti=str(claims["jti"])[:255],
                expires_at=datetime.fromtimestamp(int(claims["exp"]), UTC),
            )
        except (TypeError, ValueError):
            raise TokenError("The token's claims aren't what GitHub sends.") from None


_verifier: RunTokenVerifier | None = None
_override: RunTokenVerifier | None = None


def get_verifier(settings: DeploymentSettings) -> RunTokenVerifier:
    """One verifier (and key cache) per process, rebuilt when the settings change."""
    global _verifier
    if _override is not None:
        return _override
    if _verifier is None or _verifier.settings != settings:
        _verifier = RunTokenVerifier(settings)
    return _verifier


def set_verifier(verifier: RunTokenVerifier | None) -> None:
    """Tests: use this verifier (with a fake key fetcher), or ``None`` for the default."""
    global _override
    _override = verifier
