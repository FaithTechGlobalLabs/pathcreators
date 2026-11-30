"""What the builder reads inside Claude Code when the design gateway refuses (DES-03, DES-05).

The access pipeline's own messages talk about "AI access". The design gateway runs the same
checks (``gateway/access``), so it keeps their codes and says the same in design terms. Each
message is plain words and one next step; none quotes the request.
"""

from __future__ import annotations

from pathcreators.gateway.access.pipeline import AccessDenied

PREFIX = "PathCreators design inspiration:"

ACCESS_MESSAGES = {
    "no_token": f"{PREFIX} this device is not signed in (no builder token). Run "
    "`creator login`, then `creator setup`.",
    "bad_token": f"{PREFIX} your builder token is not valid or has expired. Run "
    "`creator login` to sign in again.",
    "builder_not_on_team": f"{PREFIX} you are no longer a builder on this team, so design "
    "inspiration is off. Ask your team leader to check the team page.",
    "builder_suspended": f"{PREFIX} your access is paused by the event team. Please talk to an "
    "organiser at the help desk.",
    "team_not_approved": f"{PREFIX} your team is not approved for this event yet. Your team "
    "leader can check the team page.",
    "team_rejected": f"{PREFIX} your team wasn't approved for this event. Your team leader can "
    "see why on the team page.",
    "team_withdrawn": f"{PREFIX} your team was withdrawn from this event. If that's a mistake, "
    "talk to your team leader or an organiser.",
    "team_suspended": f"{PREFIX} your team's access is paused by the event team. Please talk "
    "to an organiser at the help desk.",
    # DES-05: "Requests after close fail with 'event closed'".
    "event_closed": f"{PREFIX} event closed. The build window has ended, so design inspiration "
    "is off. Your code is safe in your team repo.",
    "event_unknown": f"{PREFIX} we can't find the event your sign-in belongs to. Run "
    "`creator login` again.",
    "signed_out_at_close": f"{PREFIX} the event was opened again after it closed. Computers "
    "were signed out at the close, so run `creator login` to sign in again.",
}

LIMIT_MESSAGES = {
    # "design quota reached" is the phrase the demo and the Creator docs use: keep it first.
    "design_quota": "PathCreators: design quota reached. Your team has used all {limit} of its "
    "design searches for this event. Keep building with what you found; if you need more, ask "
    "an organiser at the help desk.",
    "design_quota_none": "PathCreators: design quota reached. This event gives teams no design "
    "searches. Ask an organiser at the help desk if you think that's a mistake.",
    "design_team_rate": "PathCreators: your team is searching for design inspiration too fast "
    "(all builders together, {limit} a minute). Try again in {wait}.",
    "design_org_rate": "PathCreators: design inspiration is busy right now (every team shares "
    "FaithTech's Mobbin account). Try again in {wait}.",
    "design_paused": "PathCreators: Mobbin asked us to slow down, so design inspiration is "
    "paused for everyone for a moment. Try again in {wait}.",
    "design_unavailable": "PathCreators: we can't check your team's design quota right now, so "
    "design inspiration is paused for a moment. Try again in a minute.",
    "design_not_ready": "PathCreators: your team's design quota isn't set up yet. Try again in "
    "a minute; if this keeps happening, tell an organiser.",
    "design_disabled": "PathCreators: design inspiration is switched off on the gateway because "
    "of a configuration problem. AI still works. Tell an organiser.",
}

QUERY_TOO_SHORT = (
    "PathCreators: that design search is empty or too short. Describe what to look for in a "
    "few words, like 'checkout' or 'donation receipt'. It didn't count against your team's "
    "quota."
)

UPSTREAM_MESSAGES = {
    "not_configured": "PathCreators: design inspiration isn't set up for this event yet (the "
    "gateway has no Mobbin account). Tell an organiser.",
    "auth": "PathCreators: Mobbin rejected FaithTech's organisation account ({why}). Tell an "
    "organiser.",
    "rate": "PathCreators: Mobbin is busy (every team shares FaithTech's account). Try again in "
    "{wait}.",
    "error": "PathCreators: Mobbin didn't answer properly ({detail}). Try again shortly; tell an "
    "organiser if it keeps happening.",
    # One of these follows each, and only the true one (the give-back can fail with Redis).
    "not_charged": "This search didn't count against your team's quota.",
    "maybe_charged": "We couldn't give this search back to your team's quota just now, so it "
    "may have counted; an organiser can check.",
}


def wait_words(seconds: int | None) -> str:
    if seconds is None:
        return "about a minute"
    return "1 second" if seconds == 1 else f"{seconds} seconds"


def access_message(denial: AccessDenied) -> str:
    """The design version of an access-pipeline refusal. A code without a design version
    (``window_not_open``, which names no service) keeps the pipeline's own words."""
    return ACCESS_MESSAGES.get(denial.code, denial.message)
