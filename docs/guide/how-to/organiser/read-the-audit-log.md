# How to read the audit log

Use the [audit log](../../glossary.md#audit-log) to find out who changed what, and when: an approval, a paused builder, a quota change, a revoked invite link, a removed member. It lists every change people and PathCreators made, newest first.

**Who can do this:** [organisers](../../glossary.md#organiser) see the events they run. Admins also see every event and platform-wide changes.

## Steps

1. In the sidebar, select **Console** > **Audit log**. It opens on the event chosen in the event menu at the top right.
2. Keep **This event**, or select the choice next to it for all your events: **Every event**, **Every event you manage** or, for admins, **Every event, and platform-wide changes**.
3. Narrow the list with **Team**, **Who**, **What** and **When** (**Last hour**, **Last 24 hours**, **Last 7 days** or **Between two times**). Each filter you pick shows as a chip under the filters; select **×** on a chip to remove it.

   ![The audit log filtered to one team, with the Team filter highlighted and the newest entry below.](../../images/organiser/read-the-audit-log-1.png)

4. Under an entry, select **View details** to see the reason and the other facts recorded with it. Times in the details show their time zone, for example "Thu 3 Dec 2026, 19:11 (Asia/Beirut)".

   ![An audit log entry for a removed member with its details open: the reason, whether they were a builder, and what was revoked.](../../images/organiser/read-the-audit-log-2.png)

5. At the bottom, select **Load older entries** to see more.

**Result:** the entries you need, grouped by day (**Today**, **Yesterday**, then dates). Each names the person (or PathCreators, for automatic actions), what they did and the team. Changes to numbers show as chips, for example **Budget $30.00 → $35.00**.

Times are in the event's time zone when you look at one event, and in your own time zone when you look at all of them; hover over a time to see the exact moment. The overview's **Recent activity** shows the latest few entries; select **Open the audit log** there to come here.

## If you're an admin

- **Every event, and platform-wide changes** adds changes that belong to no event: AI gateway settings, roles and invite links.

  ![The audit log showing every event and platform-wide changes, with a reset link's details open: purpose, person and expiry time.](../../images/organiser/read-the-audit-log-3.png)

- Invite-link entries never show the link or the email address it was for.
- For AI gateway changes only, the **Change log** tab on the **AI gateway** page lists the latest changes to upstreams, keys, prices and routing.

## What you won't find

- The reason you give when you [pause someone's AI](pause-ai-for-a-team-or-builder.md): only the event's organisers see it while the pause lasts, and it is never kept in the audit log.
- Changes to an event you don't run.

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| "Nothing found" and "No entries match these filters. Try a wider time range or fewer filters." | No entry matches the filters. | Remove a chip, or pick a wider **When**. |
| "The end must be after the start." | In **Between two times**, the end is before the start. | Fix the time range. |
| "Give a full date and time." | A time in **Between two times** is incomplete. | Fill in the date and the time. |
| "That’s everything." | There are no older entries. | Nothing to do. |
| "We couldn’t load the audit log" | The page couldn't reach PathCreators. | Select **Try again**, or reload the page. |
| **Team** is greyed out | You're looking at more than one event. | Select **This event** first. |

## Related

- [How to read the console overview](read-the-console-overview.md)
- [How to revoke an unused invite link](../admin/revoke-an-invite-link.md)
- [Roles and permissions](../../reference/roles-and-permissions.md)
