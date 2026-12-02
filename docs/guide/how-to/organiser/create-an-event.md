# How to create an event

Create the [event](../../glossary.md#event) first: team leaders can register a team only once it exists, and only until it starts.

**Who can do this:** [organisers](../../glossary.md#organiser) of every event, and admins. An organiser of one event can run it but not create it.

## Before you start

- Know the date, the start time and the event's time zone.
- Agree the [spend cap](../../glossary.md#spend-cap) per team with FaithTech. It pays for each team's hosting, database and builds first; what is left is the team's [AI budget](../../glossary.md#ai-budget).

## Steps

1. In the sidebar, select **Events**, then select **New event**.

   ![The Events page with the New event button highlighted.](../../images/organiser/create-an-event-1.png)

2. Under **Basics**, enter the **Event name** and pick the **Time zone** where the event happens.
3. Under **Schedule**, set **Starts**. PathCreators fills in **Building starts**, **Ends**, **AI access opens** and **AI access closes** for a typical build night. Change any of them.

   ![The Schedule section with Starts filled in and the How it reads summary listing every time in order.](../../images/organiser/create-an-event-2.png)

4. Under **AI access**, check when builders can start and must stop using [Claude](../../glossary.md#claude): the [access window](../../glossary.md#access-window). AI access can open up to 7 days before the event and must stay open for at least 1 hour.
5. Under **Teams** and **Budgets per team**, set **Most teams**, **Most people per team**, the three budgets and the **Spend cap per team**. Leave **Approve teams automatically** off.

   ![The Teams and Budgets per team sections, with Approve teams automatically off and the Spend cap per team field highlighted.](../../images/organiser/create-an-event-3.png)

6. Select **Create event**.

**Result:** the event page opens with the message **Event created** and the status **Upcoming**. Team leaders can now register a team. To give someone an account, see [How to make invite links](make-invite-links.md).

Keep **Approve teams automatically** off for the whole event: the [pilot rules](../../../runbook/timeline.md#rules-for-the-whole-event) depend on you approving each team. Use `0` in a budget to turn that service off.

## If something goes wrong

The form lists every problem at the top (**Not quite ready: … need attention.**) and next to each field.

| You see | What it means | What to do |
| --- | --- | --- |
| "AI access has to open in the future." | The opening time has passed. | Pick a later time. |
| "AI access has to open by the time building starts, so teams can use Claude." | **AI access opens** is after **Building starts**. | Open AI access earlier. |
| "AI access can open at most 7 days before the event starts." | The opening is too early. | Pick a time within 7 days of **Starts**. |
| "AI access has to stay open for at least 1 hour." | The window is too short. | Move **AI access closes** later. |
| "AI access has to close by the time the event ends." | **AI access closes** is after **Ends**. | Close it earlier, or end the event later. You can keep AI open past the end later, on the night. |
| "Building has to start during the event: at or after its start, and before its end." | **Building starts** is outside the event. | Move it between **Starts** and **Ends**. |
| "Each team's fixed costs come to about … from set-up to teardown (…), … Raise the cap to at least $…, or make AI access shorter." | The spend cap doesn't cover a team's hosting, database and builds plus the minimum AI budget. | Raise **Spend cap per team** to the amount shown, or shorten AI access. |
| "Only FaithTech admins and organisers for every event can create events. Ask a FaithTech admin if you need one." | You manage one event only. | Ask an admin to create the event, or to make you an organiser of every event. |

## Related

- [Run your first build night](../../tutorials/organiser.md) (tutorial)
- [How to edit an event](edit-an-event.md)
- [AI budget and access window](../../explanation/ai-budget-and-access-window.md)
- [Limits and timings](../../reference/limits-and-timings.md)
- Organisers' runbook: [Create the event](../../../runbook/timeline.md#create-the-event)
