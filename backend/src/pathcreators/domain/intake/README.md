# Intake

Each member's answers about their skill level, roles, device, GitHub username and support
needs (INT-01, INT-02), and the team's project summary (INT-03). The rules live in
`service.py` (who may read and change what, what is complete) and `github.py` (the GitHub
username step). The HTTP API is `pathcreators/api/intake/`.

## GitHub usernames: the contract

The intake stores, per member: `github_username`, `github_user_id` (GitHub's stable numeric
id), `github_avatar_url`, `github_checked_at` and **`github_verified`**.

**Only invite `github_verified` ids (E07.S2).** `github_verified` is true only when the member
saved the username in the wizard *and* GitHub confirmed the account at that moment. Nothing in
the background ever sets it, because a lookup by name can't tell the member's account from a
stranger who took a renamed or deleted account's old name. Before inviting, re-resolve the id
with `refresh_github_account` (by id, which follows renames).

| State (`github.state` in the API) | Stored | Blocks the intake? | Invite? |
| --- | --- | --- | --- |
| none | no username | builders: yes (`missing`) | no |
| `verified` | username, id, `github_verified = true` | no | **yes** |
| `unchecked` | username only (GitHub couldn't answer in 5 s, rate-limited us, isn't set up, or the member checked over 10 names in 10 minutes) | no, but flagged (`attention`) | no |
| `pending_confirmation` | username plus a candidate id and avatar a background refresh found by name | no, but flagged (`attention`) | no |

- A `pending_confirmation` account is shown to the member with its avatar and login ("Is this
  you?"). Saying yes re-checks it live with `github_confirm_user_id`; if the name now belongs
  to another id, it is refused (`github_account_changed`).
- If a verified account's id no longer exists (`RefreshOutcome.GONE`), the username is cleared
  and the step is missing again, so the member is asked.
- One verified account per event: a second member saving the same verified id gets
  `github_account_taken`. Two simultaneous claims are serialised with an advisory lock.
- GitHub is never asked inside a database transaction: the API ends its read, asks GitHub
  within a 5-second deadline, then reads again and saves.
- Usernames never go into logs.

## Events

Saving a GitHub username emits, in the same transaction (the outbox), ordered with the team's
own events (aggregate `team:<team_id>`):

| Type | When | Payload (ids only) |
| --- | --- | --- |
| `intake.github_verified` | the member's verified account is new, or another one | `team_id`, `event_id`, `user_id`, `membership_id`, `github_user_id`, `previous_github_user_id` (or null) |
| `intake.github_unverified` | a verified account was replaced by a name GitHub didn't confirm, or cleared | `team_id`, `event_id`, `user_id`, `membership_id`, `previous_github_user_id` |

Saving the same verified account again (or its new login after a rename) emits nothing. Nor
does saving the login already verified while GitHub can't answer (outage, rate limit, the
per-person check limit): the verified account is kept as it is, so a degraded check never takes
repo access away. The
team repository subscribes (GIT-04, `team_repos/subscribers.py`).

## Known gap: ownership

Nothing proves a member owns the GitHub account they typed; that would need GitHub OAuth.
Accepted for now (coordinator decision, 2026-11-29): a GitHub invitation still has to be
accepted by the account's real owner, so a false claim only leads to an unwanted invitation.
E07.S2 should keep that in mind (for example, show who accepted on the team page).

## Privacy

Support needs are sensitive: only the member, their team leader (while the team is taking
part) and the event's managers can read them, and they never reach the audit log or
application logs. See `service.py`.
