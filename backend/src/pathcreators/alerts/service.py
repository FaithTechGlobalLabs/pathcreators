"""The console's view of an event's alerts and misuse flags (E12.S3), plus the platform's
alerts (upstreams), which concern every event. Read-only, a fixed number of statements
(states, then names for the teams, builders, sign-ins and pauses they mention)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.alerts.channel import channel_of
from pathcreators.alerts.messages import AlertNames, describe
from pathcreators.alerts.models import TOKEN_KINDS, AlertKind, AlertState
from pathcreators.alerts.schemas import (
    AlertOut,
    EventAlertsOut,
    TokenFlagOut,
    WebhookOut,
)
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Team
from pathcreators.domain.users.models import User
from pathcreators.gateway.access.models import AccessSuspension
from pathcreators.security.device.models import BuilderToken

RECENT = timedelta(hours=24)
MAX_ALERTS = 200


def _uuid(raw: object) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(raw)) if raw else None
    except ValueError:
        return None


async def event_alerts(db: AsyncSession, event: Event, *, now: datetime) -> EventAlertsOut:
    since = now - RECENT
    states = list(
        (
            await db.scalars(
                select(AlertState)
                .where(
                    or_(AlertState.event_id == event.id, AlertState.event_id.is_(None)),
                    or_(
                        AlertState.firing.is_(True),
                        AlertState.fired_at >= since,
                        AlertState.cleared_at >= since,
                    ),
                )
                .order_by(AlertState.firing.desc(), AlertState.fired_at.desc())
                .limit(MAX_ALERTS)
            )
        ).all()
    )
    team_ids = {s.team_id for s in states if s.team_id is not None}
    token_states = [s for s in states if AlertKind(s.kind) in TOKEN_KINDS]
    token_ids = {t for s in token_states if (t := _uuid(s.subject)) is not None}
    user_ids = {u for s in token_states if (u := _uuid((s.details or {}).get("builder_user_id")))}
    teams = (
        {t.id: t.name for t in (await db.scalars(select(Team).where(Team.id.in_(team_ids))))}
        if team_ids
        else {}
    )
    users = (
        {u.id: u.display_name for u in await db.scalars(select(User).where(User.id.in_(user_ids)))}
        if user_ids
        else {}
    )
    tokens = (
        {
            t.id: t
            for t in await db.scalars(select(BuilderToken).where(BuilderToken.id.in_(token_ids)))
        }
        if token_ids
        else {}
    )
    paused = (
        set(
            await db.scalars(
                select(AccessSuspension.user_id).where(
                    AccessSuspension.event_id == event.id,
                    AccessSuspension.user_id.in_(user_ids),
                )
            )
        )
        if user_ids
        else set()
    )

    alerts: list[AlertOut] = []
    flags: list[TokenFlagOut] = []
    for s in states:
        details = dict(s.details or {})
        builder_id = _uuid(details.get("builder_user_id"))
        names = AlertNames(
            event=event.name,
            team=teams.get(s.team_id) if s.team_id else None,
            builder=users.get(builder_id) if builder_id else None,
        )
        text = describe(s.kind, s.subject, details, names)
        alerts.append(
            AlertOut(
                id=s.id,
                kind=AlertKind(s.kind),
                subject=s.subject,
                team_id=s.team_id,
                team_name=names.team,
                headline=text.headline,
                detail=text.detail,
                next_step=text.next_step,
                active=s.firing,
                fired_at=s.fired_at,
                cleared_at=s.cleared_at,
                fire_count=s.fire_count,
                platform=s.event_id is None,
                sent=s.suppressed_reason is None,
                suppressed_reason=s.suppressed_reason,
            )
        )
        token_id = _uuid(s.subject)
        if AlertKind(s.kind) in TOKEN_KINDS and token_id is not None:
            token = tokens.get(token_id)
            flags.append(
                TokenFlagOut(
                    alert_id=s.id,
                    kind=AlertKind(s.kind),
                    active=s.firing,
                    fired_at=s.fired_at,
                    token_id=token_id,
                    team_id=s.team_id,
                    team_name=names.team,
                    builder_user_id=builder_id,
                    builder_name=names.builder,
                    device_name=token.device_name if token is not None else None,
                    networks=details.get("networks"),
                    requests=details.get("requests"),
                    signed_out=token is None or token.revoked_at is not None,
                    builder_paused=builder_id in paused,
                )
            )
    channel = await channel_of(db, event.id)
    configured = channel is not None and channel.webhook_credential_id is not None
    return EventAlertsOut(
        event_id=event.id,
        generated_at=now,
        webhook=WebhookOut(
            configured=configured,
            set_at=channel.webhook_set_at if channel is not None and configured else None,
        ),
        alerts=alerts,
        token_flags=flags,
    )
