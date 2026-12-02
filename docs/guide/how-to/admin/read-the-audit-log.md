# How to read the audit log across events

Find out who changed what, and when, across every event and the platform: for example, who revoked an invite link, who approved a team, or who changed a price.

**Who can do this:** FaithTech admins see every event and platform-wide changes. Event managers see the events they manage.

## Steps

1. In the sidebar, select **Console** > **Audit log**. It opens on the event chosen at the top right.
2. Select **Every event, and platform-wide changes**. Platform-wide changes include AI gateway settings, role and invite-link changes that belong to no event.
3. Narrow the list with **Who**, **What** and **When** (**Last hour**, **Last 24 hours**, **Last 7 days** or **Between two times**). **Team** works when you look at one event.
4. Under an entry, select **View details** to see what changed.

   ![The audit log for every event, filtered to one person, with the Every event choice, the Who filter and a View details link highlighted.](../../images/admin/read-the-audit-log-1.png)

5. At the bottom, select **Load older entries** to see more.

**Result:** entries are newest first, grouped by day, each naming the person (or "PathCreators" for automatic actions), what they did, and the event. Changes show as "before → after". Each filter you use shows as a chip under the filters; select **×** on a chip to remove it.

![An expanded entry: the revoked invite link's role, scope, purpose, expiry and whether it was locked to an address.](../../images/admin/read-the-audit-log-2.png)

Times are in your time zone when you look at every event, and in the event's time zone when you look at one. Hover a time to see the exact moment.

Invite-link entries never show the link or the email address it was for.

For AI gateway changes only, the **Change log** tab on the **AI gateway** page lists the latest 30 changes to upstreams, keys, prices and routing.

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| "Nothing found" and "No entries match these filters. Try a wider time range or fewer filters." | Nothing matches the filters. | Remove a chip, or pick a wider **When**. |
| "Give a full date and time." | **Between two times** has a half-filled date. | Fill in both the date and the time. |
| "The end must be after the start." | The end of the range is before its start. | Swap the two times. |
| "That’s everything." | There are no older entries. | Nothing to do. |
| "We couldn’t load the audit log" | The page couldn't reach PathCreators. | Select **Try again**, or [check system status](check-system-status.md). |
| **Team** is greyed out | You're looking at every event. | Select **This event** first. |

## Related

- [How to revoke an unused invite link](revoke-an-invite-link.md)
- [How to check system status](check-system-status.md)
- [Roles and permissions](../../reference/roles-and-permissions.md)
