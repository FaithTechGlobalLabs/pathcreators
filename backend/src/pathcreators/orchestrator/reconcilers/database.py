"""Reconciler for the ``database`` part (PROV-01b, DATA-01, DATA-03), plus the size job and
the maintenance actions the console offers.

Provisioning, idempotently:

1. keep the password the team already has (read back from Secret ``team-db``), or make one;
2. create or converge the role and database on the teams server (``TeamsDatabaseAdmin``);
3. write Secret ``team-db`` into the team namespace: ``database_url`` with
   ``sslmode=verify-full``, the ``PG*`` variables and the server's CA as ``ca.crt``.

The password exists only in the cluster Secret and, briefly, in this process. It is never
stored in the platform database, logged or returned by the API.

``check_sizes`` runs every ``teams_database_size_check_interval_seconds`` and applies the size
policy to every provisioned team database, one team at a time under that team's lock, then
exports each database's size against its limit as metrics (``teams_database.metrics``, E07.S5);
``maintain`` runs the console's maintenance requests (cleanup window, compact, end, check:
ADR-005's recovery path) from the team's job. ``teardown`` drops the database and the role
for a team withdrawn or rejected before the event.
"""

from __future__ import annotations

import base64
import secrets
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import asyncpg
import structlog
from sqlalchemy import select

from pathcreators.integrations.kubernetes import (
    KubernetesApi,
    KubernetesError,
    ObjectRef,
    get_kubernetes_api,
)
from pathcreators.integrations.kubernetes.team_namespace import DB_SECRET_NAME, render_db_secret
from pathcreators.integrations.teams_database import (
    RoleSettings,
    SizeState,
    TeamsDatabaseAdmin,
    TeamsDatabaseSettings,
)
from pathcreators.integrations.teams_database.metrics import SizeGauges, SizeSample
from pathcreators.orchestrator.framework import (
    PartResult,
    PeriodicJob,
    ReconcileContext,
    ReconcileError,
    register,
)
from pathcreators.orchestrator.reconcilers.namespace import k8s_failure
from pathcreators.orchestrator.state.machine import PartState
from pathcreators.orchestrator.state.models import (
    DatabaseSizeState,
    TeamEnvironment,
    TeamEnvironmentPart,
)
from pathcreators.settings import get_settings

if TYPE_CHECKING:
    from pathcreators.orchestrator.framework.engine import Orchestrator

log = structlog.get_logger(__name__)

SIZE_JOB = "teams_database.size_check"
NEAR_SIZE_JOB = "teams_database.size_check_near"
NEAR_STATES = (
    DatabaseSizeState.NEAR_LIMIT.value,
    DatabaseSizeState.READ_ONLY.value,
    DatabaseSizeState.STOPPED.value,
)
"""Checked every ``teams_database_size_check_near_interval_seconds`` too (R-04)."""


def database_failure(action: str, exc: BaseException) -> ReconcileError:
    """Driver errors in words, without the driver's message (it can name hosts and users)."""
    if isinstance(exc, asyncpg.PostgresError):
        code = getattr(exc, "sqlstate", None) or "unknown"
        if code.startswith("28"):  # invalid authorization: the admin URL is wrong
            return ReconcileError(
                f"The teams database server refused the admin login while trying to {action}"
                f" (SQLSTATE {code}). Check the teams_database_admin_url secret.",
                retryable=False,
            )
        return ReconcileError(f"The teams database server refused to {action} (SQLSTATE {code}).")
    return ReconcileError(
        f"Could not reach the teams database server to {action} ({type(exc).__name__})."
    )


class DatabaseReconciler:
    part = "database"
    title = "Database"
    depends_on: tuple[str, ...] = ("namespace",)

    def __init__(
        self,
        api: KubernetesApi | None = None,
        admin: TeamsDatabaseAdmin | None = None,
        settings: TeamsDatabaseSettings | None = None,
    ) -> None:
        self._api = api
        self._admin = admin
        self.settings = settings or get_settings(TeamsDatabaseSettings)
        self._server_prepared = False
        self.size_gauges = SizeGauges()
        self.periodic = (
            PeriodicJob(
                SIZE_JOB, self.settings.teams_database_size_check_interval_seconds, self.check_sizes
            ),
            PeriodicJob(
                NEAR_SIZE_JOB,
                self.settings.teams_database_size_check_near_interval_seconds,
                self.check_near_sizes,
            ),
        )

    @property
    def api(self) -> KubernetesApi:
        if self._api is None:
            self._api = get_kubernetes_api()
        return self._api

    @property
    def admin(self) -> TeamsDatabaseAdmin:
        if self._admin is None:
            url = self.settings.teams_database_admin_url
            if url is None:
                raise ReconcileError(
                    "The teams database admin connection is not set up"
                    " (secret teams_database_admin_url).",
                    retryable=False,
                )
            self._admin = TeamsDatabaseAdmin(
                url.get_secret_value(),
                role_settings=RoleSettings(
                    connection_limit=self.settings.teams_database_connection_limit,
                    statement_timeout=self.settings.teams_database_statement_timeout,
                    idle_in_transaction_timeout=self.settings.teams_database_idle_in_transaction_timeout,
                    temp_file_limit=self.settings.teams_database_temp_file_limit,
                ),
            )
        return self._admin

    def _ca_pem(self) -> str:
        path = self.settings.teams_database_ca_file
        if not path:
            raise ReconcileError(
                "The teams database CA certificate is not set up (teams_database_ca_file),"
                " so team apps could not verify the server.",
                retryable=False,
            )
        try:
            return Path(path).read_text()
        except OSError:
            raise ReconcileError(
                f"Can't read the teams database CA certificate at {path}.", retryable=False
            ) from None

    async def _existing_password(self, namespace: str, role: str) -> str | None:
        try:
            secret = await self.api.get(ObjectRef("v1", "Secret", DB_SECRET_NAME, namespace))
        except KubernetesError as exc:
            raise k8s_failure("read the team's database Secret", exc) from None
        data = (secret or {}).get("data") or {}
        try:
            user = base64.b64decode(data.get("PGUSER", "")).decode()
            password = base64.b64decode(data.get("PGPASSWORD", "")).decode()
        except ValueError:
            return None
        return password if user == role and password else None

    async def reconcile(self, ctx: ReconcileContext) -> PartResult:
        spec = ctx.spec
        role = database = spec.database_name
        ca_pem = self._ca_pem()
        admin = self.admin
        password = await self._existing_password(spec.namespace, role) or secrets.token_hex(24)
        try:
            if not self._server_prepared:
                await admin.prepare_server(self.settings.teams_database_maintenance_databases)
                self._server_prepared = True
            await admin.provision(
                database=database,
                role=role,
                password=password,
                stopped=spec.database_size_state == DatabaseSizeState.STOPPED.value,
            )
        except (asyncpg.PostgresError, OSError, TimeoutError) as exc:
            raise database_failure("create the team's database", exc) from None

        secret = render_db_secret(
            namespace=spec.namespace,
            host=self.settings.teams_database_host,
            port=self.settings.teams_database_port,
            database=database,
            role=role,
            password=password,
            ca_pem=ca_pem,
        )
        del password
        try:
            await self.api.apply(secret)
        except KubernetesError as exc:
            raise k8s_failure("write the team's database Secret", exc) from None
        ref = f"{spec.namespace}/{DB_SECRET_NAME}"
        return PartResult(
            details={
                "database": database,
                "role": role,
                "host": self.settings.teams_database_host,
                "secret": ref,
                "tls": "verify-full",
            },
            db_secret_ref=ref,
        )

    # --- size limit (DATA-03) -----------------------------------------------------------

    def limit_mb(self, env: TeamEnvironment) -> int:
        return env.database_size_limit_mb or self.settings.teams_database_size_limit_mb

    async def check_one(self, env: TeamEnvironment, now: datetime) -> None:
        """Apply the size policy to one team's database and record the result on ``env``."""
        cleanup_open = env.database_cleanup_until is not None and env.database_cleanup_until > now
        if env.database_cleanup_until is not None and not cleanup_open:
            env.database_cleanup_until = None
        previous = (
            SizeState(env.database_size_state)
            if env.database_size_state in SizeState.__members__.values()
            else None
        )
        state, size = await self.admin.enforce_size(
            database=env.database_name,
            role=env.database_name,
            limit_mb=self.limit_mb(env),
            previous=previous,
            cleanup_open=cleanup_open,
            previous_bytes=env.database_size_bytes,
        )
        env.database_size_state = DatabaseSizeState(state.value).value
        env.database_size_bytes = size
        env.database_size_checked_at = now

    async def check_near_sizes(self, orchestrator: Orchestrator) -> None:
        """The size job for databases at 80 % or more, read-only or stopped: one long write
        must not outrun the limit between two full sweeps (R-04)."""
        await self.check_sizes(orchestrator, near_only=True)

    async def check_sizes(self, orchestrator: Orchestrator, *, near_only: bool = False) -> None:
        """The periodic size job: every provisioned database (or, ``near_only``, those near
        or over their limit), each under its team's lock (a team whose job is running is
        checked next time)."""
        now = orchestrator.clock()
        async with orchestrator.database.session() as session:
            query = (
                select(TeamEnvironment.team_id)
                .join(TeamEnvironmentPart)
                .where(TeamEnvironmentPart.part == self.part)
                .where(TeamEnvironmentPart.state == PartState.SUCCEEDED.value)
            )
            if near_only:
                query = query.where(TeamEnvironment.database_size_state.in_(NEAR_STATES))
            team_ids = (await session.scalars(query)).all()
        for team_id in team_ids:
            async with orchestrator.team_lock(team_id) as got:
                if not got:
                    continue
                async with orchestrator.database.session() as session:
                    env = (
                        await session.scalars(
                            select(TeamEnvironment).where(TeamEnvironment.team_id == team_id)
                        )
                    ).one_or_none()
                    if env is None:
                        continue
                    try:
                        await self.check_one(env, now)
                    except (asyncpg.PostgresError, OSError, TimeoutError, ReconcileError) as exc:
                        # One team's database never stops the check for the others.
                        log.warning(
                            "teams_db.size_check_failed",
                            team_id=str(team_id),
                            error=type(exc).__name__,
                        )
                    await session.commit()
        await self.publish_sizes(orchestrator)

    async def publish_sizes(self, orchestrator: Orchestrator) -> None:
        """Export what the sweep recorded: each provisioned database's size against its limit
        (a team whose check failed this time keeps its last known size)."""
        async with orchestrator.database.session() as session:
            rows = (
                (
                    await session.execute(
                        select(TeamEnvironment)
                        .join(TeamEnvironmentPart)
                        .where(TeamEnvironmentPart.part == self.part)
                        .where(TeamEnvironmentPart.state == PartState.SUCCEEDED.value)
                        .where(TeamEnvironment.database_size_bytes.is_not(None))
                    )
                )
                .scalars()
                .all()
            )
            samples = [
                SizeSample(
                    event=str(env.event_id),
                    team=str(env.team_id),
                    size_bytes=int(env.database_size_bytes or 0),
                    limit_mb=self.limit_mb(env),
                )
                for env in rows
            ]
        self.size_gauges.publish(samples)

    # --- maintenance and teardown -------------------------------------------------------

    async def maintain(self, env: TeamEnvironment, action: str, now: datetime) -> None:
        """One maintenance action, from the team's job (so under its lock). Updates the size
        fields on ``env``; the caller commits and audits."""
        try:
            if action == "cleanup":
                minutes = self.settings.teams_database_cleanup_minutes
                env.database_cleanup_until = now + timedelta(minutes=minutes)
            elif action == "compact":
                await self.admin.compact(
                    database=env.database_name,
                    role=env.database_name,
                    limit=self.settings.teams_database_compact_timeout,
                )
            elif action == "end":
                env.database_cleanup_until = None
            elif action != "check":
                raise ReconcileError(f"Unknown maintenance action {action!r}.", retryable=False)
            await self.check_one(env, now)
        except (asyncpg.PostgresError, OSError, TimeoutError) as exc:
            raise database_failure(f"run {action}", exc) from None

    async def teardown(self, ctx: ReconcileContext) -> None:
        name = ctx.spec.database_name
        try:
            await self.admin.drop(database=name, role=name)
        except (asyncpg.PostgresError, OSError, TimeoutError) as exc:
            raise database_failure("remove the team's database", exc) from None


register(DatabaseReconciler)
