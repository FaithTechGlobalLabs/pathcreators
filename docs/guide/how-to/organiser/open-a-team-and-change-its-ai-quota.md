# How to open a team and change its AI quota

Open a team's panel to see everything about it in one place, and give it more (or less) AI when it needs it, for example when it shows **AI budget 80%+**.

**Who can do this:** [organisers](../../glossary.md#organiser) of the event, and admins.

## Before you start

- The team is approved. A team gets its [AI quota](../../glossary.md#ai-quota) when you approve it.
- A team's [AI budget](../../glossary.md#ai-budget) can't go above the event's spend cap minus the team's hosting, database and build costs. The dialog shows that maximum. To go higher, an admin must raise the event's [spend cap](../../glossary.md#spend-cap).

## Steps

1. In the sidebar, select **Console** > **Teams**. To see only teams with problems, select [**Needs attention**](../../glossary.md#needs-attention) above the table.
2. Select the team's name. Its panel opens, with the tabs **Overview**, **Members**, **Quota**, **Repo and deploy** and **Activity**.

   ![The console's Teams table, with each team's status, members, intake, deploy, AI usage and Needs attention badges.](../../images/organiser/open-a-team-and-change-its-ai-quota-1.png)

3. Select **Change AI quota**.

   ![A team's panel with Change AI quota highlighted, above the Needs attention list and the usage bars.](../../images/organiser/open-a-team-and-change-its-ai-quota-2.png)

4. Change the **AI budget (US dollars)**. PathCreators rounds it to whole cents. Change the other limits only if you need to (**Token limit**, **Request limit**, **Requests per minute**, **Burst**, **Requests at once**).
5. Optional: write a **Reason** for the [audit log](../../glossary.md#audit-log).
6. Select **Save quota**.

   ![The Change AI quota dialog with a new AI budget, the other limits, a reason and the Save quota button.](../../images/organiser/open-a-team-and-change-its-ai-quota-3.png)

**Result:** you see "… AI quota is saved." The **Quota** tab shows the new values and **Changed by hand: it no longer follows the event's defaults.** Changes reach every builder within seconds; usage so far is kept.

![The Quota tab after saving: a $40.50 budget, the limits, and a note that the quota was changed by hand.](../../images/organiser/open-a-team-and-change-its-ai-quota-4.png)

A quota changed by hand no longer follows the event's defaults, so later changes to the event's budgets don't reach this team.

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| "The most AI budget … can have is …: the event's spend cap minus its hosting, database and build costs." | The budget is above the maximum. | Enter the maximum or less, or ask an admin to raise the spend cap. |
| "The budget is at or below what the team has already spent (…)." | Saving would stop the team's AI at once. | Enter more, unless you mean to stop it. To stop AI, [pause it](pause-ai-for-a-team-or-builder.md) instead. |
| "Change at least one value first." | Nothing was changed. | Change a value, or select **Cancel**. |
| "… has no AI quota yet. Teams get one when they are approved." | The team isn't approved. | [Approve the team](approve-or-reject-teams.md) first. |
| "… : give a whole number." | A limit has decimals or isn't a number. | Use a whole number. |

## Related

- [How to read the console overview](read-the-console-overview.md)
- [AI budget and access window](../../explanation/ai-budget-and-access-window.md)
- Organisers' runbook: [AI budget used up](../../../runbook/support-playbook.md#ai-budget-used-up)
