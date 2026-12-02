# How to keep AI access open longer

Move the time [AI access](../../glossary.md#access-window) closes later, for example when the build night runs over. Builders keep working with the sign-in they have; nobody needs to do anything on their laptop.

**Who can do this:** [organisers](../../glossary.md#organiser) of the event, and admins.

## Before you start

- AI access has opened. Before that, change the closing time by [editing the event](edit-an-event.md).
- AI access can stay open until **24 hours after the event ends** at the latest, because builders' sign-ins run out then. The dialog shows the exact latest time.

## Steps

1. In the sidebar, select **Console**. The overview opens on your event.
2. At the top right, select **Keep AI access open longer**.

   ![The console overview header with the Keep AI access open longer button highlighted, next to the more-actions button and the event menu.](../../images/organiser/keep-ai-access-open-longer-1.png)

3. In **New closing time**, pick the new time, in the event's time zone.
4. Optional: write a **Reason**. It goes in the event's audit log.
5. Select **Keep it open**.

   ![The Keep AI access open longer dialog with the latest allowed time, a new closing time and the Keep it open button.](../../images/organiser/keep-ai-access-open-longer-2.png)

**Result:** you see "AI access now stays open until …" and the line above the cards shows the new time. Changes reach every builder within a minute.

You can do the same from the event page: on the **Schedule** tab, under **AI access**, select **Keep AI access open longer**.

### After AI access has closed

The same button reopens AI access (on the event page it is called **Reopen AI access**). Within an hour of the close, builders carry on as before. After that hour every builder is signed out, so each must run `creator login` again, and the [close-out](../../glossary.md#close-out) of repositories and databases pauses until AI access closes again. See [How to close out an event](close-out-an-event.md).

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| "AI access can stay open at most … hours after the event ends, because builders' sign-ins run out then. Pick an earlier time." | The new time is past the limit. | Pick a time no later than the one the dialog shows. |
| "Pick a time later than when AI access closes now. To end it sooner, close it now." | The new time is earlier than the current closing time. | Pick a later time, or [close AI access early](close-ai-access-early.md). |
| "Pick a time in the future." | The time has passed. | Pick a later time. |
| "Each team's fixed costs come to about … from set-up to teardown (…), … Raise the cap to at least $…, or make AI access shorter." | More hours cost more hosting and builds, and the spend cap doesn't cover them. | Pick an earlier time, or ask an admin to raise the spend cap. |

## Related

- [How to close AI access early](close-ai-access-early.md)
- [AI budget and access window](../../explanation/ai-budget-and-access-window.md)
- [Limits and timings](../../reference/limits-and-timings.md)
- Organisers' runbook: [Close](../../../runbook/timeline.md#close)
