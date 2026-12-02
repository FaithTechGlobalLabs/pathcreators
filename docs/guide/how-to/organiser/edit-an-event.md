# How to edit an event

Change an [event](../../glossary.md#event)'s name, times, team limits or budgets. You can change everything until [AI access](../../glossary.md#access-window) opens; after that, some fields are locked.

**Who can do this:** [organisers](../../glossary.md#organiser) of the event, and admins.

## Steps

1. In the sidebar, select **Events**, select your event, then select **Edit event**.

   ![The event page header with the Edit event button highlighted.](../../images/organiser/edit-an-event-1.png)

2. Change the fields you need.
3. In the bar at the bottom (**You have unsaved changes**), select **Save changes**. To undo your changes instead, select **Discard**.

   ![The edit form with Most teams changed and the bar at the bottom showing Discard and Save changes.](../../images/organiser/edit-an-event-2.png)

**Result:** the event page opens with the message **Changes saved**. Only the fields you changed are saved.

## Why some fields are locked

Once AI access opens, builders are already working with the times and budgets you set, so these fields lock:

- the time zone and every time (**Starts**, **Building starts**, **Ends**, **AI access opens**, **AI access closes**);
- the default budgets (**AI tokens per team**, **AI requests per team**, **Design searches per team**);
- **Miro boards**.

A locked field says **Locked: AI access has opened.** and the **Schedule** section shows a lock note. For an organiser, the lock note reads "Locked because AI access has opened. The name and team limits still change, and the spend cap can go down."

![The Schedule section after AI access has opened: every time is read-only and a lock note explains why.](../../images/organiser/edit-an-event-3.png)

You can still change the **Event name**, **Most teams**, **Most people per team** and **Approve teams automatically** (keep it off). You can lower the **Spend cap per team**, but only an admin can raise it.

To change times or budgets once AI access is open, use the tools made for it:

- to give AI more time, [keep AI access open longer](keep-ai-access-open-longer.md);
- to stop it now, [close AI access early](close-ai-access-early.md);
- to give one team more AI, [change its AI quota](open-a-team-and-change-its-ai-quota.md).

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| "Only an admin can raise this now. You can still lower it." under **Spend cap per team** | You tried to raise the cap after AI access opened. | Ask an admin to raise it, or change one team's AI quota instead. |
| "We couldn't save the event." | PathCreators refused the change; the reason is underneath. | Fix what it says and save again. |
| "AI access has to open in the future." | You changed **AI access opens** to a time that has passed. | Pick a later time. |

The time rules are the same as when you [create an event](create-an-event.md#if-something-goes-wrong).

## Related

- [How to create an event](create-an-event.md)
- [AI budget and access window](../../explanation/ai-budget-and-access-window.md)
- [Limits and timings](../../reference/limits-and-timings.md)
