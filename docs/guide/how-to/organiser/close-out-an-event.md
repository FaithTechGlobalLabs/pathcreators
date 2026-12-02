# How to close out an event

End the event cleanly: teams keep their work, nothing is kept longer than promised, and you have a record of what happened to each team.

**Who can do this:** [organisers](../../glossary.md#organiser) of the event, and admins.

Most of the [close-out](../../glossary.md#close-out) runs by itself once [AI access](../../glossary.md#access-window) closes. Your job is to warn teams, then read the **Close-out** page and act on failures. What happens to each team's repository, app and database, and when, is in the runbook's [Close-out](../../../runbook/close-out.md).

## Before you start

- About 15 minutes before AI access closes, remind teams to commit and push (`git push`) and to export anything from their [team board](../../glossary.md#team-board) (Miro) they want to keep. PathCreators also emails every member an hour before AI access closes.
- Let AI access close at its time. Close it early only to end the event early ([how](close-ai-access-early.md)).

## Steps

1. The morning after, in the sidebar, select **Console** > **Close-out**.
2. Read the top line: **No failures**, or the number of teams with failures.
3. In the table, check each team's **Repository**, **App** and **Database**, and its **Problems**. If a step failed, select **Retry** next to it.

   ![The Close-out page: No failures, four counters, Export as CSV, and one row per team with its repository, app, database and problems.](../../images/organiser/close-out-an-event-1.png)

4. Select **Export as CSV** and keep the file with your event records.
5. Come back weekly until 30 days after the event, until every team is finished.

**Result:** every team shows its repository as read-only or moved to the leader, its app **Removed** and its database **Deleted**. **Teams finished** shows every approved team.

The usual order, counted from the event's end (or from when AI access closed, if later):

| When | What happens |
| --- | --- |
| AI access closes | Builders' next prompt says the event is closed. They can still push. |
| An hour later | Every builder is signed out, repositories become read-only, and each database is copied. |
| Up to 30 days | The team leader can move the repository to their own GitHub account. |
| 14 days | Each team's app is removed. |
| 30 days | Each database and its copy are deleted. |

The 14 and 30 days are platform settings: check them with FaithTech before your first event.

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| A row shows **Failed** and a **Retry** button under **Problems** | One close-out step failed, for example GitHub refused a change or the database copy failed. | Select **Retry**. If it fails again, send the platform team the step name and the error line. |
| **Missing from the org** | The repository isn't in FaithTech's GitHub organisation any more. | Tell the platform team. |
| A team asks for more time after the close | AI access has closed. | Select **Keep AI access open longer** to reopen it. After the first hour, every builder must run `creator login` again, and the close-out starts over when AI access closes again. |
| "That retry didn't go through." | PathCreators couldn't start the retry. | Reload the page and try again. |

## Related

- [How to close AI access early](close-ai-access-early.md)
- [How to keep AI access open longer](keep-ai-access-open-longer.md)
- [How a build night works](../../explanation/how-a-build-night-works.md)
- Organisers' runbook: [Close](../../../runbook/timeline.md#close), [Close-out](../../../runbook/close-out.md) and [After the event](../../../runbook/timeline.md#after-the-event)
