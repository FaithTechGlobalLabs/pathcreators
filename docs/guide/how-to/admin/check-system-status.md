# How to check system status

Check whether PathCreators is up and can reach its database, for example when people report errors or before an event starts.

**Who can do this:** admins.

## Steps

1. In the sidebar, under **Admin**, select **System status**.
2. Read the status next to the title.

   ![The System status page: API healthy and DB connected next to the title, then the version, environment and database schema revision.](../../images/admin/check-system-status-1.png)

3. If you report a problem to the platform team, include the **Version**, **Environment** and **Database schema revision** shown below it.

**Result:** "API: healthy · DB: connected" means PathCreators is up. The page checks again every 15 seconds, so you can leave it open.

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| "API: healthy · DB: connected" | Everything this page checks is working. | Nothing. If people still see errors, check **Console** > **Alerts** and [the audit log](../organiser/read-the-audit-log.md). |
| "API: degraded · DB: unavailable" | The API is up but can't reach its database. Most pages fail until it's back. | Tell the platform team at once. |
| "API: degraded · DB: not configured" | The API has no database settings. | Tell the platform team. |
| "API: unreachable · DB: unknown" and "The API didn’t answer, so there are no details to show." | The API didn't answer at all, or your connection dropped. | Check your own connection first, then tell the platform team. |

This page checks the API and its database only. Problems with an AI provider show on the [AI gateway](../../glossary.md#ai-gateway)'s **Upstream pool** tab (**Failing, cooling down**) and reach admins by email ("An AI provider connection is failing").

## Related

- [How to read the routing and capacity tabs](read-routing-and-capacity.md)
- [How to read the audit log](../organiser/read-the-audit-log.md)
- [Getting help](../../explanation/getting-help.md)
