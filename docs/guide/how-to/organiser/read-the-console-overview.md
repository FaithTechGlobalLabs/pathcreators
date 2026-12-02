# How to read the console overview and act on "Needs attention"

Use the [console](../../glossary.md#console) overview during the event to see, in one screen, what needs you now.

**Who can do this:** [organisers](../../glossary.md#organiser) of the event, and admins.

## Before you start

- Your event exists. The overview is most useful from the week before, when teams are approved, until the close.

## Steps

1. In the sidebar, select **Console**. It opens on **Overview**. If you manage more than one event, pick yours in the event menu at the top right.
2. Read the five cards. Each opens its own section when you select it:
   - **Teams**: how many teams, and how many need attention.
   - **To approve**: teams waiting for you.
   - **Open help**: help requests nobody has resolved, and how long the oldest has waited.
   - **AI spend**: what teams have spent on AI so far, against their caps.
   - **Alerts**: problems still happening.
3. Under [**Needs attention**](../../glossary.md#needs-attention), select a team. Its panel opens.

   ![The console overview: the AI access line, five cards, the Needs attention list and Recent activity.](../../images/organiser/read-the-console-overview-1.png)

4. In the panel's **Needs attention** list, use the fix next to each badge, for example **Change AI quota** or **Open the help inbox**.

   ![A team's panel with each Needs attention badge next to its fix: Change AI quota, Open the help inbox, See who is missing, See members.](../../images/organiser/read-the-console-overview-2.png)

**Result:** when a problem is fixed, its badge goes away and the team leaves **Needs attention** when nothing is left. The line above the cards always says whether AI access is open and how long is left.

## What each badge asks you to do

| Badge | What it means | The fix in the team's panel |
| --- | --- | --- |
| **Waiting for approval** | The team has registered. | **Approve** ([how](approve-or-reject-teams.md)) |
| **Setup failed** | Its hosting space or database couldn't be set up. | **Retry setup**. If it fails again, see the [support playbook](../../../runbook/support-playbook.md#a-teams-setup-failed). |
| **AI budget 80%+** | The team has used most of its AI budget. | **Change AI quota** ([how](open-a-team-and-change-its-ai-quota.md)) |
| **Asked for help** | A help request is open. | **Open the help inbox** ([how](answer-help-requests.md)) |
| **GitHub username missing** | A builder hasn't given a GitHub username in the intake. | **See who is missing**, then nudge them. |
| **Builder not signed in** | A builder hasn't signed in with [Creator](../../glossary.md#creator) yet. | **See members** |
| **Invite failed** or **Invite waiting over 24 h** | A GitHub invitation to the repository failed or wasn't accepted. | **See members**, then **Resend invite** in the member's **⋯** menu. |
| **No repository** | The team has no repository yet. | **Create repository** |
| **Repository problem**, **Not deployed yet** or **Last deploy failed** | Something is wrong with the code or the app. | **See repo and deploy** |
| **Database nearly full** | The team's database is close to its limit. | **See the database** |

For the full list of statuses, see [Statuses and badges](../../reference/statuses-and-badges.md).

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| **Console** isn't in the sidebar | Your account doesn't have the **Organiser** role. | Ask an admin for the role. |
| The cards show another event | The console remembers the last event you looked at. | Pick your event in the event menu at the top right. |
| Numbers look old | The teams list refreshes every 30 seconds. | Reload the page. |

## Related

- [Run your first build night](../../tutorials/organiser.md) (tutorial)
- [How to read the audit log](read-the-audit-log.md) (the full history behind **Recent activity**)
- [Screens](../../reference/screens.md)
- Organisers' runbook: [During the event](../../../runbook/timeline.md#during-the-event)
