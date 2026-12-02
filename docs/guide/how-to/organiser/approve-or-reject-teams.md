# How to approve or reject teams

Approve each team that registers for your event. Until you do, the team gets no [repository](../../glossary.md#repository), no [hosting space](../../glossary.md#hosting-space) and no AI.

**Who can do this:** [organisers](../../glossary.md#organiser) of the event, and admins.

## Before you start

- At least one [team leader](../../glossary.md#team-leader) has registered a team. Teams waiting for you show under **Waiting for approval** on the event page, and in **To approve** on the [console](../../glossary.md#console) overview.
- Teams can be approved or rejected until the event ends.

## Approve a team

1. In the sidebar, select **Events**, then select your event. The **Teams** tab lists the teams **Waiting for approval** first.
2. Next to the team, select **Approve**.

   ![The Waiting for approval table on the event page, with an Approve and a Reject button on each team's row.](../../images/organiser/approve-or-reject-teams-1.png)

3. Optional: write a **Note for the team leader**. It goes in the approval email. Then select **Approve team**.

   ![The Approve Guide Harbor dialog with a short note for the team leader and the Approve team button.](../../images/organiser/approve-or-reject-teams-2.png)

**Result:** you see "… is approved. We've emailed the team leader." The team moves to **Approved**, its space starts being set up, and its builders can use [Claude](../../glossary.md#claude) once [AI access](../../glossary.md#access-window) opens.

## Reject a team

Reject a team that can't take part as it is. The leader gets your reason by email, so say what would fix it.

1. Next to the team, select **Reject**.
2. Enter a **Reason**, in a sentence or two.
3. Select **Reject team**.

   ![The Reject Guide Harbor dialog with a reason that says what to fix, and the red Reject team button.](../../images/organiser/approve-or-reject-teams-3.png)

**Result:** you see "… was rejected. We've emailed the team leader your reason." The team moves to **Not approved or withdrawn**, still registered. You can approve it later with **Approve** on the same row.

## Approve on your phone

The event page works the same on a phone: each waiting team is a card with **Approve** and **Reject**.

1. Open the menu, select **Events**, then select your event.
2. Under **Waiting for approval**, select **Approve** on the team's card.

   ![The event page on a phone, with Approve and Reject under a waiting team.](../../images/organiser/approve-or-reject-teams-4.png)

3. Select **Approve team**.

   ![The approval dialog on a phone, with an optional note and the Approve team button at the bottom.](../../images/organiser/approve-or-reject-teams-5.png)

You can also approve from the console: in **Console** > **Teams**, select **To approve**, then use the **⋯** menu on the team's row.

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| "Tell the team leader why, in a sentence, so they know what to fix." | You selected **Reject team** without a reason. | Write the reason, then select **Reject team** again. |
| "… already has as many approved teams as it can take (…). Reject one, or raise the event's team limit, then approve this one." | The event is full. | [Edit the event](edit-an-event.md) and raise **Most teams**, or reject another team first. |
| "This team was withdrawn, so it can't be approved or rejected." | The leader withdrew the team. | Nothing to do. |
| "… has ended, so teams can't be approved or rejected." | The event's end time has passed. | Nothing to do. |

## Related

- [Run your first build night](../../tutorials/organiser.md) (tutorial)
- [Statuses and badges](../../reference/statuses-and-badges.md)
- [How a build night works](../../explanation/how-a-build-night-works.md)
- Organisers' runbook: [Approving teams](../../../runbook/timeline.md#approving-teams). Keep **Approve teams automatically** off for the whole event ([why](../../../runbook/timeline.md#rules-for-the-whole-event)).
