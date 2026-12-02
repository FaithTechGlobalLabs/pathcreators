# How to remove an upstream safely

Take an [upstream](../../glossary.md#upstream) out of the AI gateway when you stop using that provider account. Disable it first, check nothing breaks, then remove it.

**Who can do this:** [admins](../../glossary.md#admin).

## Before you start

- Check that each event that uses it has another upstream: in **Console** > **AI routing**, read **Serves this event?** ([how](read-routing-and-capacity.md#read-an-events-routing)). If it's an event's only upstream, that event's builders lose AI on their next prompt.
- Avoid removing an upstream while an event's AI access is open, unless it is failing.

## Steps

1. In the sidebar, select **AI gateway**. The **Upstream pool** tab opens.
2. Select **⋯** on the upstream's row, then **Disable…**.

   ![The row menu of guide-demo-upstream, with Edit, Disable, Rotate key and Remove; Disable is highlighted.](../../images/admin/remove-an-upstream-1.png)

3. Select **Disable**. Within seconds the gateway stops sending requests to it, and they go to each event's other upstreams.
4. Wait a few minutes, then check in **Console** > **AI routing** that requests are served by the other upstreams.
5. Back on the **Upstream pool** tab, select **⋯** on the upstream's row, then **Remove…**.
6. Type the upstream's name in **Type <name> to confirm**, then select **Remove**.

   ![The Remove guide-demo-upstream? box with the name typed to confirm and the Remove button highlighted.](../../images/admin/remove-an-upstream-2.png)

**Result:** the upstream leaves the pool and every event's routing. Its usage history stays, and its key stays stored. To stop using the key as well, [retire it](rotate-or-retire-a-key.md#retire-a-key).

If you skip disabling, the remove box warns: "Requests it serves now move to the other upstreams of each event. If it is an event's only upstream, that event's builders lose AI on their next prompt."

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| **Remove** stays greyed out | The name you typed doesn't match. | Type the name exactly as shown. |
| "This upstream is still in use. Disable it instead." | Something still refers to it, so it can't be removed. | Keep it disabled. A disabled upstream serves nothing. |
| Builders at an event say Claude stopped answering | That event had no other upstream. | Select **⋯** > **Enable…** on the upstream (if not removed yet), or [add an upstream](add-an-ai-upstream.md). |

## Related

- [How to add an AI upstream](add-an-ai-upstream.md)
- [How to read the routing and capacity tabs](read-routing-and-capacity.md)
- [How to read the audit log](../organiser/read-the-audit-log.md)
