# How to read the audit log

Use the audit log to find out who changed what, and when: an approval, a paused builder, a quota change, a removed member. It lists every change people and PathCreators made, newest first.

**Who can do this:** event managers of the event, and FaithTech admins.

## Steps

1. In the sidebar, select **Console** > **Audit log**.
2. Keep **This event** to see your event only, or select **Every event** for all the events you manage.
3. Narrow the list with **Team**, **Who**, **What** and **When** (for example **Last hour**). Each filter you pick shows as a chip under the row; select **×** on a chip to remove it.

   ![The audit log filtered to one team, with the Team filter highlighted and the newest entry below.](../../images/organiser/read-the-audit-log-1.png)

4. Under an entry, select **View details** to see the reason and the other facts recorded with it.

   ![An audit log entry for a removed member with its details open: the reason, whether they were a builder, and what was revoked.](../../images/organiser/read-the-audit-log-2.png)

**Result:** the entries you need, grouped by day (**Today**, **Yesterday**, then dates). Changes to numbers show as chips, for example **Budget $30.00 → $35.00**. At the bottom, select **Load older entries** to see more.

Times are in the event's time zone; hover over a time to see the exact moment. The overview's **Recent activity** shows the latest few entries; select **Open the audit log** there to come here.

## What you won't find

- The reason you give when you pause someone's AI: it is shown only to the event's managers while the pause lasts, and never kept in the audit log.
- Changes to another organiser's event that you don't manage.

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| "Nothing found" | No entry matches the filters. | Try a wider time range or fewer filters. |
| "The end must be after the start." | In **Between two times**, **Until** is before **From**. | Fix the time range. |
| "Give a full date and time." | A time in **Between two times** is incomplete. | Fill in the date and the time. |
| "We couldn't load the audit log" | The page couldn't reach PathCreators. | Select **Try again**, or reload the page. |

## Related

- [How to read the console overview](read-the-console-overview.md)
- [Roles and permissions](../../reference/roles-and-permissions.md)
