# How to read the routing and capacity tabs

Check where an event's Claude requests go (its [routing](../../glossary.md#routing)), and whether the AI accounts can serve every team at full budget. Do this before each event and when organisers see a capacity warning.

**Who can do this:** [admins](../../glossary.md#admin). [Organisers](../../glossary.md#organiser) can read an event's routing but not change it.

## Before you start

- [Add at least one upstream](add-an-ai-upstream.md).

## Read an event's routing

1. In the sidebar, select **Console** > **AI routing**.
2. At the top right of the page, choose the event.
3. Under **Which upstream served each request**, read **Served by**. A request that failed over shows "after:" and the upstreams it tried first, with why they failed. **Usage per upstream** totals requests, tokens and cost.

   ![No requests counted per upstream yet, then the latest requests with time, team, upstream, result and cost; Served by highlighted.](../../images/admin/read-routing-and-capacity-1.png)

4. Under **Routing for <event>**, read **Serves this event?**: "Yes, tier 1" for the primary, higher tiers for fallbacks, or "No:" and the reason.

   ![An event's routing: roles Primary and Fallback 1, with Serves this event? highlighted, showing Yes, tier 1 and Yes, tier 2.](../../images/admin/read-routing-and-capacity-2.png)

**Result:** you know which upstreams serve the event, in what order. "This event uses the default: every enabled upstream serves at its own tier." means nobody set routing for it.

With the default routing, each **Role** shows what serves now: the upstream at tier 1 as **Primary**, the next as **Fallback 1**, and so on. Saving the form gives the event its own routing.

## Change an event's routing

1. On the same page, in each upstream's **Role**, choose **Primary**, **Fallback 1** to **Fallback 3**, or **Not used**. An upstream left at **Not used** stops serving this event.
2. Under **Kinds of upstream allowed**, tick the kinds this event may use.
3. In **Models builders may use**, enter comma-separated patterns, for example `claude-*`.
4. In **Default model**, enter the model served when a builder asks for one that isn't allowed. Leave it empty to refuse such requests.
5. Select **Save routing**, then select **Save routing** again in the confirm box.

**Result:** "Saved. The gateway uses it from the next request." The page now says "This event has its own routing."

## Read the capacity

1. In the sidebar, select **AI gateway**, then the **Capacity** tab.
2. Read each measure's **Capacity** and where it **Comes from**: **Upstream limits** (added up from the enabled upstreams) or **Server settings** (a fixed figure, used when no upstream declares that limit). "not set" means nothing is known.

   ![The Capacity tab: AI requests and tokens per hour come from upstream limits; builders at the same time and design calls per hour are not set.](../../images/admin/read-routing-and-capacity-3.png)

**Result:** event pages check each event against these figures, counting the busiest hour as 2× the average. Organisers see "Capacity looks fine", or "This event may need more than our AI and design accounts can serve". When a measure is "not set", they see "We couldn't check capacity for everything" and are told to ask an admin. Enter the upstream limits below. A measure no upstream limit covers, such as design calls per hour, comes from the server settings, which the platform team sets.

## Enter an upstream's limits

1. On the **Capacity** tab, under **Limits per upstream**, select **Edit limits** on the upstream's row.
2. Enter the limits of the provider account behind it: **Requests per minute**, **Tokens per minute**, **Requests at the same time**, **Share of the load (weight)**. Leave a field empty if you don't know it.
3. Select **Save limits**.

   ![The Limits of guide-demo-upstream box with 50 requests and 40000 tokens per minute, and Save limits highlighted.](../../images/admin/read-routing-and-capacity-4.png)

**Result:** the capacity table adds up the new limits at once.

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| "No: …" under **Serves this event?** | The upstream doesn't serve this event, for the reason shown (for example, it's disabled or its kind isn't allowed). | Fix the reason, or leave it if that's intended. |
| "Allow at least one model." | **Models builders may use** is empty. | Enter at least one pattern, for example `claude-*`. |
| "No requests yet" | Nobody at this event has used Claude yet. | Nothing to do. |
| "No requests counted per upstream yet" | The gateway hasn't served a request for this event yet. Requests it didn't serve itself, such as demo data, aren't counted. | Nothing to do. |
| "Use a whole number, or leave it empty." | A limit has letters, decimals or spaces. | Enter a whole number. |
| "Only FaithTech admins can change the AI gateway." | You're signed in as an organiser, not an admin. | Ask an admin. |

## Related

- [How to add an AI upstream](add-an-ai-upstream.md)
- [How to remove an upstream safely](remove-an-upstream.md)
- [Limits and timings](../../reference/limits-and-timings.md)
