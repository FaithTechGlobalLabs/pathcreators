# How to close AI access early

End [AI access](../../glossary.md#access-window) for the whole event now, before its closing time. Use it only to end the event early: at the planned time AI access closes by itself.

**Who can do this:** [organisers](../../glossary.md#organiser) of the event, and admins.

## Before you start

- AI access is open.
- Tell teams first: they should commit and push their code (`git push`). Their code stays safe in their team repositories either way.
- Closing early is final in the same way as the planned close: **an hour later**, every builder is signed out, every repository becomes read-only, and the [close-out](../../glossary.md#close-out) starts. To stop one team or one person instead, [pause their AI](pause-ai-for-a-team-or-builder.md).

## Steps

1. In the sidebar, select **Console**. The overview opens on your event.
2. At the top right, select **⋯** (**More event actions**), then select **Close AI access now…**.

   ![The console overview header with the more-actions menu open on Close AI access now.](../../images/organiser/close-ai-access-early-1.png)

3. Optional: write a **Reason**. It goes in the event's audit log.
4. Type the event's name in the box under **Type … to confirm**.
5. Select **Close AI access**.

   ![The Close AI access dialog: what builders will see, an optional reason, the event's name typed to confirm, and the red Close AI access button.](../../images/organiser/close-ai-access-early-2.png)

**Result:** you see "AI access is closed. Builders see "event closed" on their next prompt." The line above the cards says "AI access was closed early, …" and the event menu at the top right shows **AI closed early** beside the event's phase. The event itself stays **Live** until its end time. Builders keep their code and can still `git push`.

You can do the same from the event page: on the **Schedule** tab, under **AI access**, select **Close AI access now**. That dialog doesn't ask you to type the event's name, so check you are on the right event.

## Changed your mind?

Select **Keep AI access open longer** and pick a new closing time: it reopens AI access. Do it within the hour if you can: after the hour, every builder must run `creator login` again. See [How to keep AI access open longer](keep-ai-access-open-longer.md#after-ai-access-has-closed).

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| **Close AI access** stays greyed out | The typed name doesn't match the event's name exactly. | Type the name as it is shown in bold above the box. |
| "AI access for this event hasn't opened yet, so there is nothing to close. To change when it opens or closes, edit the event." | AI access isn't open yet. | [Edit the event](edit-an-event.md) instead. |
| "AI access for this event has already closed." | Someone closed it already, or its time passed. | Nothing to do. Reload the page. |

## Related

- [How to close out an event](close-out-an-event.md)
- [AI budget and access window](../../explanation/ai-budget-and-access-window.md)
- Organisers' runbook: [Close](../../../runbook/timeline.md#close) and [Close-out](../../../runbook/close-out.md)
