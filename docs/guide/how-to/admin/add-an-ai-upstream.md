# How to add an AI upstream

Add an [upstream](../../glossary.md#upstream) to send builders' Claude requests to a provider account: a new Anthropic key, Claude on Amazon Bedrock or Google Vertex AI, or another provider.

**Who can do this:** FaithTech admins.

## Before you start

- [Add the provider's key](add-an-ai-key.md) first, with the kind that matches the upstream.
- Have the provider's API address, for example `https://api.anthropic.com`. For a cloud provider, also have its region (and the Google Cloud project for Vertex AI).
- Decide its **Tier**. Tier 1 serves first; higher tiers take over when the lower ones fail. Several upstreams of the same tier share the load.

## Steps

1. In the sidebar, select **AI gateway**, then select **Add upstream** on the **Upstream pool** tab.
2. Enter a **Name**: a short lower-case id such as `bedrock-1`, with no spaces.
3. In **Kind**, choose **Anthropic API key**, **Claude through a cloud provider** or **Another AI provider (translated)**. For a cloud provider, choose the **Cloud** and enter the **Region** (and **Google Cloud project**).
4. Enter the **Address**.
5. In **Key**, choose the stored key. Only keys of the matching kind are listed.
6. Enter the **Tier**. For any kind except an Anthropic API key, also enter **Model it serves**: the provider's model id.
7. Select **Add upstream**, then select **Add upstream** again in the confirm box.

   ![The Add an upstream panel filled in with a name, kind, address, key and tier 4, and the Add upstream button highlighted.](../../images/admin/add-an-ai-upstream-1.png)

**Result:** PathCreators says "Added <name>. Gateways pick it up within seconds." The upstream joins the pool, and every event that uses the default routing can use it at its tier.

![The Upstream pool with the new upstream guide-demo-upstream at tier 4, using the key guide-admin-demo-key.](../../images/admin/add-an-ai-upstream-2.png)

This guide's screenshots use a test upstream, `guide-demo-upstream`, pointing at a local stand-in for a provider (`http://127.0.0.1:58961`). It was removed afterwards.

## Next

- Enter its account limits on the **Capacity** tab, so event pages can check capacity: [How to read the routing and capacity tabs](read-routing-and-capacity.md#enter-an-upstreams-limits).
- If an event has its own routing, choose this upstream's role there: [Read an event's routing](read-routing-and-capacity.md#read-an-events-routing).
- An upstream of the kind **Another AI provider (translated)** only serves after its capability test passes. The **Kind** column says "Capability test not run yet" until then.

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| "Give the upstream a short name, for example bedrock-1." | **Name** is empty. | Enter a name. |
| "upstream name '…' must be a short lower-case id" | The name has capitals, spaces or other characters. | Use lower-case letters, digits and hyphens, for example `bedrock-eu-2`. |
| "Enter the provider's API address." | **Address** is empty. | Enter the address. |
| "upstream …: base_url must be an http(s) URL" | **Address** isn't a web address. | Enter the full address, starting with `https://`. |
| "An upstream with this name already exists. Pick another name." | The name is taken. | Pick another name. |
| The **Key** list is empty | No stored key has the kind this upstream needs. | [Add a key](add-an-ai-key.md) of the right kind. |
| **Status** shows **Failing, cooling down** and a "Last error" | Requests to it fail (wrong key, address or region). | Select **⋯** > **Edit…** to fix it, or **Disable…** it. |

## Related

- [How to remove an upstream safely](remove-an-upstream.md)
- [How to set and schedule model prices](set-and-schedule-model-prices.md)
- [AI budget and access window](../../explanation/ai-budget-and-access-window.md)
