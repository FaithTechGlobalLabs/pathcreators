"""/api/teams: register a team, invite people, manage members (REG-01 … REG-06).

Who may do what (the API is the authority; the web app only hides buttons):

* **Register** (``POST /api/teams``): anyone signed in, for an event that hasn't started, if
  they aren't on a team there yet and the event has room. They become the leader of a
  *pending* team.
* **See a team**: its members, its last leader (after a withdrawal), and event managers of its
  event and admins. Anyone else gets 404, so team ids reveal nothing.
* **Invite, cancel invites, join links, remove people, hand over, withdraw**: the leader only.
* **Builder flag**: each member for themselves, the leader for anyone (REG-03).
* **Leave**: any member except the leader.
* **Approve or reject** (E05.S4, D-11): event managers of the team's event and admins, with a
  reason for a rejection; the leader is told by email. ``GET /api/teams/events/{event_id}``
  lists the event's teams for them. An event can approve teams as they register instead
  (``events.auto_approve_teams``).
* **Accept an invite**: anyone signed in with the token; an email invite only for the address
  it was sent to. Previewing an invite needs no sign-in, so the join page can say what it is.

X-10 additions:

* ``GET /api/teams/mine`` lists your teams live first, then upcoming, then past, each with
  ``event_phase``, ``is_builder``, ``my_intake`` (status, "step N of M" through the required
  answers, ``next_field``, ``editable``) and one ``next_action`` ``{kind, label, href}`` for the
  card's primary button (``domain/teams/mine.py``). One statement.
* ``TeamOut.members[]`` carry ``initials``, the GitHub ``github_username`` only once GitHub
  verified it, and ``avatar_url`` (``https://github.com/<username>.png``, else null: show the
  initials).
* The invite preview adds ``team_status`` (pending or approved) and ``member_avatars``
  (initials and whether it's the leader; no names before sign-in) next to ``members`` and
  ``full``.

Everything that changes a team writes an audit entry in the same transaction, and approval,
rejection, withdrawal, leaving, removal and builder changes also write a domain event
(``team.approved``, ``team.rejected``, ``team.withdrawn``, ``team.member_left``,
``team.member_removed``, ``team.builder_changed``) to the outbox, dispatched after the response
(``pathcreators.outbox.after_commit``). Errors answer ``{"detail": {"code", "message"}}`` with
words a person can act on.

Importing this module registers the team ``EventRoleSource``, so ``require_event_role`` sees
participant, builder and leader roles from membership.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status

from pathcreators import outbox
from pathcreators.db.session import Database, get_database
from pathcreators.domain.events.models import Event
from pathcreators.domain.intake.devices import device_matrix
from pathcreators.domain.teams import roles as _roles  # noqa: F401  (registers the role source)
from pathcreators.domain.teams.approval import Decision, decide, event_teams
from pathcreators.domain.teams.decisions import approved_count
from pathcreators.domain.teams.manager_removal import remove_member_as_manager
from pathcreators.domain.teams.mine import my_teams
from pathcreators.domain.teams.models import InviteKind, MemberRole, Team, TeamStatus
from pathcreators.domain.teams.notify import (
    join_url,
    send_decision,
    send_invite,
    send_withdrawn,
)
from pathcreators.domain.teams.schemas import (
    AcceptOut,
    DecisionIn,
    EventBriefOut,
    EventTeamOut,
    EventTeamsOut,
    InviteIn,
    InviteOut,
    InvitePreviewOut,
    InvitesOut,
    JoinLinkOut,
    LeaderIn,
    ManagerRemovalIn,
    ManagerRemovalOut,
    MemberInitialsOut,
    MemberOut,
    MemberPatch,
    MemberRemovedOut,
    OpenEventOut,
    TeamIn,
    TeamOut,
    TeamPermissionsOut,
    TeamSummaryOut,
    TokenIn,
)
from pathcreators.domain.teams.service import (
    TeamError,
    accept_invite,
    create_email_invite,
    create_join_link,
    event_of,
    get_team,
    members_of,
    membership_of,
    open_events,
    open_invites,
    preview_invite,
    register_team,
    registration_open,
    remove_member,
    revoke_invite,
    set_builder,
    transfer_leadership,
    withdraw_team,
)
from pathcreators.domain.teams.settings import TeamSettings
from pathcreators.domain.users.roles import Role
from pathcreators.integrations.email import EmailDeliveryError
from pathcreators.security.auth.dependencies import (
    Auth,
    CurrentUser,
    Db,
    csrf_protect,
    require_event_role,
)
from pathcreators.security.auth.email_provider import mask_email
from pathcreators.security.auth.roles import Principal
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/teams", tags=["teams"])

Manager = Annotated[Principal, Depends(require_event_role(Role.EVENT_MANAGER))]
Databases = Annotated[Database, Depends(get_database)]

STATUS_OF: dict[str, int] = {
    "not_found": status.HTTP_404_NOT_FOUND,
    "forbidden": status.HTTP_403_FORBIDDEN,
    "email_unconfirmed": status.HTTP_403_FORBIDDEN,
    "invite_wrong_account": status.HTTP_403_FORBIDDEN,
    "invalid_team_name": status.HTTP_422_UNPROCESSABLE_CONTENT,
    "invalid_email": status.HTTP_422_UNPROCESSABLE_CONTENT,
    "invite_invalid": status.HTTP_410_GONE,
    "too_many_invites": status.HTTP_429_TOO_MANY_REQUESTS,
    "reason_required": status.HTTP_422_UNPROCESSABLE_CONTENT,
    "reason_too_long": status.HTTP_422_UNPROCESSABLE_CONTENT,
    "email_not_sent": status.HTTP_503_SERVICE_UNAVAILABLE,
}
"""Every other code is a conflict with the team's current state (409)."""


def _now() -> datetime:
    return datetime.now(UTC)


def _http(problem: TeamError) -> HTTPException:
    return HTTPException(
        status_code=STATUS_OF.get(problem.code, status.HTTP_409_CONFLICT),
        detail={"code": problem.code, "message": problem.message, **problem.extra},
    )


def _not_found() -> HTTPException:
    return _http(TeamError("not_found", "We can't find that team."))


def _settings() -> TeamSettings:
    return get_settings(TeamSettings)


async def _team_out(db: Db, team: Team, user: Principal) -> TeamOut:
    """The team as ``user`` may see it, or 404 if they may not."""
    membership = await membership_of(db, team.id, user.user_id)
    if membership is not None:
        my_role: Literal["leader", "member", "viewer"] = (
            "leader" if membership.role == MemberRole.LEADER.value else "member"
        )
    elif team.leader_user_id == user.user_id and team.status == TeamStatus.WITHDRAWN.value:
        my_role = "leader"
    elif await user.has_event_role(db, team.event_id, Role.EVENT_MANAGER):
        my_role = "viewer"
    else:
        raise _not_found()
    event = await event_of(db, team)
    live = team.status != TeamStatus.WITHDRAWN.value
    changes_open = live and registration_open(event, _now())
    return TeamOut(
        id=team.id,
        name=team.name,
        status=TeamStatus(team.status),
        event=EventBriefOut.of(event),
        leader_user_id=team.leader_user_id,
        members=[MemberOut.of(m) for m in await members_of(db, team.id)],
        my_user_id=user.user_id,
        my_role=my_role,
        permissions=TeamPermissionsOut(
            manage=live and membership is not None and my_role == "leader",
            edit_own_flag=membership is not None and changes_open,
            leave=membership is not None and my_role == "member" and changes_open,
            changes_open=changes_open,
        ),
        created_at=team.created_at,
        withdrawn_at=team.withdrawn_at,
        decided_at=team.decided_at,
        decision_reason=team.decision_reason,
    )


async def _reload(db: Db, team_id: uuid.UUID, user: Principal) -> TeamOut:
    team = await get_team(db, team_id)
    if team is None:
        raise _not_found()
    await db.refresh(team)
    return await _team_out(db, team, user)


async def _invites_out(db: Db, team_id: uuid.UUID) -> InvitesOut:
    now = _now()
    invites = await open_invites(db, team_id, now)
    link = next((i for i in invites if i.kind == InviteKind.LINK.value), None)
    return InvitesOut(
        invites=[InviteOut.of(i) for i in invites if i.kind == InviteKind.EMAIL.value],
        join_link=None
        if link is None
        else JoinLinkOut(
            id=link.id,
            created_at=link.created_at,
            expires_at=link.expires_at,
            expired=link.expires_at <= now,
        ),
    )


async def _require_leader(db: Db, team_id: uuid.UUID, user: Principal) -> Team:
    """For reads only; every change checks leadership again under the team's row lock."""
    team = await get_team(db, team_id)
    if team is None:
        raise _not_found()
    if team.leader_user_id != user.user_id:
        await _team_out(db, team, user)  # 404 for strangers, so ids reveal nothing
        raise _http(TeamError("forbidden", "Only the team leader can do this."))
    return team


# --- registering and listing --------------------------------------------------------------


@router.get(
    "/open-events",
    summary="Events you can register a team for (not started yet), soonest first",
    response_model=list[OpenEventOut],
)
async def read_open_events(user: CurrentUser, db: Db) -> list[OpenEventOut]:
    return [OpenEventOut.of(row) for row in await open_events(db, user.user_id, _now())]


@router.get(
    "/mine",
    summary="The teams you're on, live first, each with your intake and your next step",
    response_model=list[TeamSummaryOut],
)
async def read_my_teams(user: CurrentUser, db: Db) -> list[TeamSummaryOut]:
    teams = await my_teams(db, user.user_id, matrix=device_matrix(), now=_now())
    return [TeamSummaryOut.of(item) for item in teams]


@router.post(
    "",
    summary="Register a team for an event; you become its leader",
    response_model=TeamOut,
    status_code=status.HTTP_201_CREATED,
)
async def register(
    body: TeamIn, user: CurrentUser, db: Db, database: Databases, background: BackgroundTasks
) -> TeamOut:
    try:
        team = await register_team(
            db,
            event_id=body.event_id,
            name=body.name,
            user_id=user.user_id,
            is_builder=body.is_builder,
            now=_now(),
        )
    except TeamError as problem:
        raise _http(problem) from None
    await db.commit()
    if team.status == TeamStatus.APPROVED.value:  # auto-approved: team.approved is waiting
        background.add_task(outbox.after_commit, database)
    return await _team_out(db, team, user)


# --- an event's teams, for its managers (E05.S4) -------------------------------------------


@router.get(
    "/events/{event_id}",
    summary="Every team registered for an event, waiting ones first (event managers)",
    response_model=EventTeamsOut,
)
async def read_event_teams(event_id: uuid.UUID, user: Manager, db: Db) -> EventTeamsOut:
    event = await db.get(Event, event_id)
    if event is None:  # pragma: no cover - require_event_role answers 404 first
        raise _http(TeamError("not_found", "We can't find that event."))
    rows = await event_teams(db, event_id)
    return EventTeamsOut(
        event_id=event.id,
        max_teams=event.max_teams,
        approved=await approved_count(db, event.id),
        pending=sum(1 for r in rows if r.team.status == TeamStatus.PENDING.value),
        auto_approve_teams=event.auto_approve_teams,
        decisions_open=_now() < event.ends_at,
        teams=[EventTeamOut.of(r) for r in rows],
    )


# --- joining (no team id: the token says which team) --------------------------------------


@router.post(
    "/invites/preview",
    summary="What an invite or join link is for (no sign-in needed)",
    response_model=InvitePreviewOut,
    dependencies=[Depends(csrf_protect)],
)
async def preview(body: TokenIn, db: Db) -> InvitePreviewOut:
    try:
        found = await preview_invite(db, body.token, _now())
    except TeamError as problem:
        raise _http(problem) from None
    return InvitePreviewOut(
        kind=InviteKind(found.invite.kind),
        team_name=found.team.name,
        team_status=TeamStatus(found.team.status),
        leader_name=found.leader_name,
        event=EventBriefOut.of(found.event),
        members=found.members,
        full=found.members >= found.event.max_team_size,
        member_avatars=[
            MemberInitialsOut(initials=initials, is_leader=is_leader)
            for initials, is_leader in found.member_initials
        ],
        sent_to=mask_email(found.invite.email) if found.invite.email else None,
        expires_at=found.invite.expires_at,
    )


@router.post(
    "/invites/accept",
    summary="Join a team with an invite or join link",
    response_model=AcceptOut,
)
async def accept(body: TokenIn, user: CurrentUser, db: Db) -> AcceptOut:
    try:
        team, joined = await accept_invite(
            db, body.token, user_id=user.user_id, user_email=user.email, now=_now()
        )
    except TeamError as problem:
        raise _http(problem) from None
    await db.commit()
    return AcceptOut(team_id=team.id, joined=joined)


# --- one team ------------------------------------------------------------------------------


@router.get("/{team_id}", summary="A team, its members and their roles", response_model=TeamOut)
async def read_team(team_id: uuid.UUID, user: CurrentUser, db: Db) -> TeamOut:
    team = await get_team(db, team_id)
    if team is None:
        raise _not_found()
    return await _team_out(db, team, user)


@router.get(
    "/{team_id}/invites",
    summary="Open email invites and the join link (leader)",
    response_model=InvitesOut,
)
async def read_invites(team_id: uuid.UUID, user: CurrentUser, db: Db) -> InvitesOut:
    await _require_leader(db, team_id, user)
    return await _invites_out(db, team_id)


@router.post(
    "/{team_id}/invites",
    summary="Invite someone by email (leader)",
    response_model=InviteOut,
    status_code=status.HTTP_201_CREATED,
)
async def invite_by_email(
    team_id: uuid.UUID, body: InviteIn, user: CurrentUser, db: Db, auth: Auth
) -> InviteOut:
    await _require_leader(db, team_id, user)
    try:
        invite, token, event = await create_email_invite(
            db,
            team_id,
            email=body.email,
            actor_id=user.user_id,
            now=_now(),
            ttl_hours=_settings().teams_invite_ttl_hours,
        )
    except TeamError as problem:
        raise _http(problem) from None
    # Commit first, so the team's row lock isn't held while we talk to the mail server.
    await db.commit()
    try:
        await send_invite(
            auth.email,
            to=invite.email or "",
            event=event,
            link=join_url(auth.config.public_base_url, token),
            expires_at=invite.expires_at,
        )
    except EmailDeliveryError:
        # Nobody received it, so it must not keep working: cancel it, with the reason audited.
        try:
            await revoke_invite(
                db,
                team_id,
                invite.id,
                actor_id=user.user_id,
                now=_now(),
                reason="email_not_sent",
            )
            await db.commit()
        except TeamError:  # pragma: no cover - cancelled or used in the meantime
            await db.rollback()
        raise _http(
            TeamError(
                "email_not_sent",
                "We couldn't send the invite email just now. Try again in a minute, or share "
                "your team's join link instead.",
            )
        ) from None
    return InviteOut.of(invite)


@router.delete(
    "/{team_id}/invites/{invite_id}",
    summary="Cancel an email invite (leader)",
    response_model=InvitesOut,
)
async def cancel_invite(
    team_id: uuid.UUID, invite_id: uuid.UUID, user: CurrentUser, db: Db
) -> InvitesOut:
    await _require_leader(db, team_id, user)
    try:
        await revoke_invite(db, team_id, invite_id, actor_id=user.user_id, now=_now())
    except TeamError as problem:
        raise _http(problem) from None
    await db.commit()
    return await _invites_out(db, team_id)


@router.post(
    "/{team_id}/join-link",
    summary="Make a new join link (leader). The old one stops working",
    response_model=JoinLinkOut,
    status_code=status.HTTP_201_CREATED,
)
async def make_join_link(team_id: uuid.UUID, user: CurrentUser, db: Db, auth: Auth) -> JoinLinkOut:
    await _require_leader(db, team_id, user)
    try:
        link, token = await create_join_link(
            db,
            team_id,
            actor_id=user.user_id,
            now=_now(),
            ttl_hours=_settings().teams_join_link_ttl_hours,
        )
    except TeamError as problem:
        raise _http(problem) from None
    await db.commit()
    return JoinLinkOut(
        id=link.id,
        created_at=link.created_at,
        expires_at=link.expires_at,
        expired=False,
        url=join_url(auth.config.public_base_url, token),
    )


@router.delete(
    "/{team_id}/join-link",
    summary="Turn off the join link (leader)",
    response_model=InvitesOut,
)
async def turn_off_join_link(team_id: uuid.UUID, user: CurrentUser, db: Db) -> InvitesOut:
    await _require_leader(db, team_id, user)
    current = (await _invites_out(db, team_id)).join_link
    if current is None:
        raise _http(TeamError("not_found", "Your team doesn't have a join link."))
    try:
        await revoke_invite(db, team_id, current.id, actor_id=user.user_id, now=_now())
    except TeamError as problem:
        raise _http(problem) from None
    await db.commit()
    return await _invites_out(db, team_id)


@router.patch(
    "/{team_id}/members/{user_id}",
    summary="Mark a member as builder or participant (yourself, or anyone as leader)",
    response_model=TeamOut,
)
async def change_member(
    team_id: uuid.UUID,
    user_id: uuid.UUID,
    body: MemberPatch,
    user: CurrentUser,
    db: Db,
    database: Databases,
    background: BackgroundTasks,
) -> TeamOut:
    try:
        changed = await set_builder(
            db,
            team_id,
            target_user_id=user_id,
            is_builder=body.is_builder,
            actor_id=user.user_id,
            now=_now(),
        )
    except TeamError as problem:
        raise _http(problem) from None
    await db.commit()
    if changed:  # team.builder_changed is waiting
        background.add_task(outbox.after_commit, database)
    return await _reload(db, team_id, user)


@router.delete(
    "/{team_id}/members/{user_id}",
    summary="Leave the team (your own id), or remove a member (leader)",
    response_model=MemberRemovedOut,
)
async def remove(
    team_id: uuid.UUID,
    user_id: uuid.UUID,
    user: CurrentUser,
    db: Db,
    auth: Auth,
    database: Databases,
    background: BackgroundTasks,
) -> MemberRemovedOut:
    try:
        replaced = await remove_member(
            db,
            team_id,
            target_user_id=user_id,
            actor_id=user.user_id,
            now=_now(),
            ttl_hours=_settings().teams_join_link_ttl_hours,
        )
    except TeamError as problem:
        raise _http(problem) from None
    await db.commit()
    background.add_task(outbox.after_commit, database)  # team.member_left / member_removed
    link = None
    if replaced is not None:
        new, token = replaced
        link = JoinLinkOut(
            id=new.id,
            created_at=new.created_at,
            expires_at=new.expires_at,
            expired=False,
            url=join_url(auth.config.public_base_url, token),
        )
    return MemberRemovedOut(team_id=team_id, user_id=user_id, join_link=link)


@router.post(
    "/{team_id}/members/{user_id}/manager-removal",
    summary="Take someone off a team at any time, with a reason (event managers)",
    response_model=ManagerRemovalOut,
)
async def remove_as_manager(
    team_id: uuid.UUID,
    user_id: uuid.UUID,
    body: ManagerRemovalIn,
    user: CurrentUser,
    db: Db,
    database: Databases,
    background: BackgroundTasks,
) -> ManagerRemovalOut:
    """Works after the event has started, unlike a leader's removal (E14.S6 R-15). Emits
    ``team.member_removed``, which revokes the person's builder tokens and repository access."""
    try:
        was_builder = await remove_member_as_manager(
            db,
            team_id,
            target_user_id=user_id,
            principal=user,
            reason=body.reason,
            now=_now(),
        )
    except TeamError as problem:
        raise _http(problem) from None
    await db.commit()
    background.add_task(outbox.after_commit, database)  # team.member_removed
    return ManagerRemovalOut(team_id=team_id, user_id=user_id, was_builder=was_builder)


@router.post(
    "/{team_id}/leader",
    summary="Hand leadership to another member (leader)",
    response_model=TeamOut,
)
async def hand_over(team_id: uuid.UUID, body: LeaderIn, user: CurrentUser, db: Db) -> TeamOut:
    try:
        await transfer_leadership(
            db, team_id, new_leader_id=body.user_id, actor_id=user.user_id, now=_now()
        )
    except TeamError as problem:
        raise _http(problem) from None
    await db.commit()
    return await _reload(db, team_id, user)


@router.post(
    "/{team_id}/withdraw",
    summary="Withdraw the team before the event (leader). Members are told by email",
    response_model=TeamOut,
)
async def withdraw(
    team_id: uuid.UUID,
    user: CurrentUser,
    db: Db,
    auth: Auth,
    database: Databases,
    background: BackgroundTasks,
) -> TeamOut:
    try:
        withdrawal = await withdraw_team(db, team_id, actor_id=user.user_id, now=_now())
    except TeamError as problem:
        raise _http(problem) from None
    await db.commit()
    background.add_task(outbox.after_commit, database)
    sent = await send_withdrawn(
        auth.email,
        to=withdrawal.notify,
        event=withdrawal.event,
        team_name=withdrawal.team.name,
        public_base_url=auth.config.public_base_url,
    )
    log.info("teams.withdrawn", team_id=str(team_id), notified=sent)
    return await _reload(db, team_id, user)


# --- approval (E05.S4) ---------------------------------------------------------------------


async def _decide(
    team_id: uuid.UUID,
    decision: Decision,
    body: DecisionIn,
    user: Principal,
    db: Db,
    auth: Auth,
    database: Database,
    background: BackgroundTasks,
) -> EventTeamOut:
    try:
        decided = await decide(
            db, team_id, decision, principal=user, reason=body.reason, now=_now()
        )
    except TeamError as problem:
        raise _http(problem) from None
    team = decided.team
    await db.commit()
    # Committed: the decision, its audit entry and its domain event stand together. Dispatch
    # runs after the response; the email is best effort.
    background.add_task(outbox.after_commit, database)
    sent = await send_decision(
        auth.email,
        to=decided.leader_email,
        approved=decision is Decision.APPROVE,
        event=decided.event,
        team_name=team.name,
        team_id=team.id,
        reason=team.decision_reason,
        public_base_url=auth.config.public_base_url,
    )
    log.info(
        "teams.decided",
        team_id=str(team.id),
        status=team.status,
        previous_status=decided.previous_status.value,
        leader_notified=sent,
    )
    [row] = await event_teams(db, team.event_id, team_id=team.id)
    return EventTeamOut.of(row)


@router.post(
    "/{team_id}/approve",
    summary="Approve a team (event managers). Its builders get the builder role",
    response_model=EventTeamOut,
)
async def approve(
    team_id: uuid.UUID,
    body: DecisionIn,
    user: CurrentUser,
    db: Db,
    auth: Auth,
    database: Databases,
    background: BackgroundTasks,
) -> EventTeamOut:
    return await _decide(team_id, Decision.APPROVE, body, user, db, auth, database, background)


@router.post(
    "/{team_id}/reject",
    summary="Reject a team, with a reason the leader gets by email (event managers)",
    response_model=EventTeamOut,
)
async def reject(
    team_id: uuid.UUID,
    body: DecisionIn,
    user: CurrentUser,
    db: Db,
    auth: Auth,
    database: Databases,
    background: BackgroundTasks,
) -> EventTeamOut:
    return await _decide(team_id, Decision.REJECT, body, user, db, auth, database, background)
