# How to remove a member during the event

Take someone off a team yourself, for example when they joined the wrong team. There is no button for this in the console yet: it is a command, run in a terminal.

**Who can do this:** [organisers](../../glossary.md#organiser) of the event and admins, from a computer that can reach the platform's database (usually the platform team's).

Usually you don't need this: the team leader can [remove a member](../team-leader/remove-a-teammate-or-cancel-an-invite.md) from the team page, and anyone can **Leave team**. To stop someone using AI without taking them off the team, [pause their AI](pause-ai-for-a-team-or-builder.md) instead.

## Before you start

- You need the team's ID. In **Console** > **Teams**, select the team: its panel opens and the address bar ends in `team=<team ID>`. Copy that ID.
- You need the email address of the person to remove, and a short reason. The reason goes in the event's audit log.
- You can't remove the team leader this way. Ask the leader to hand leadership to someone else first, or reject or withdraw the team.
- If you don't have access to the platform's database, send the platform team the team ID, the person's email, your email and the reason.

## Steps

1. Open a terminal in the PathCreators code, on a machine with the platform's `database_url` secret.
2. Run the command, with your own values:

   ```
   just backend::sync
   cd backend && uv run python -m pathcreators.domain.teams remove-member \
       --team <team ID> --user <their email> --as <your email> --reason "<why, in a sentence>"
   ```

3. Check that it prints "Removed … from the team. Delivered … outbox event(s): their tokens are revoked and their repository access is being taken back."

**Result:** the person is off the team. Their [Claude Code](../../glossary.md#claude-code) sign-ins stop before the command returns, and their repository access follows within seconds. The [audit log](../../glossary.md#audit-log) shows the removal under your name, with your reason. A person you paused stays paused, even on another team of the same event.

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| "Not removed (leader_cannot_leave): The team leader can't be removed. Ask them to hand leadership to someone else first, or withdraw the team." | The person is the team leader. | Ask the leader to hand over leadership, or reject the team. |
| "Not removed (not_found): That person isn't on this team." | Wrong email or wrong team ID. | Check both in the team's panel (**Members** tab). |
| "Not removed (forbidden): Only an organiser can remove people from a team this way." | The `--as` account doesn't manage this event. | Use your own email, or ask an admin to run it. |
| "Not removed (reason_required): Say why, in a sentence. It goes in the event's audit log." | `--reason` is empty. | Add a reason. |
| "No working account with the --as email address." | Your email is wrong or your account is turned off. | Use the email you sign in with. |
| "database_url is not set. Run `just init-secrets`." | The machine can't reach the platform's database. | Run it where the secret is set up, or ask the platform team. |

## Related

- [How to pause AI for a team or a builder](pause-ai-for-a-team-or-builder.md)
- [How to read the audit log](read-the-audit-log.md)
- Organisers' runbook: [Someone joins or leaves late](../../../runbook/support-playbook.md#someone-joins-or-leaves-late) and the [rules for the whole event](../../../runbook/timeline.md#rules-for-the-whole-event)
