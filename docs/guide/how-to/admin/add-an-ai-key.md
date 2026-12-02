# How to add an AI provider key

Store an AI [provider key](../../glossary.md#provider-key) in PathCreators so an [upstream](../../glossary.md#upstream) can use it. Builders never see keys: the [AI gateway](../../glossary.md#ai-gateway) signs their requests for them.

**Who can do this:** [admins](../../glossary.md#admin).

## Before you start

- Create the key at the provider (for example, in the Anthropic console). Keep it at hand to paste; don't save it anywhere else.
- Pick a short name for it, for example `anthropic-key-2`.

## Steps

1. In the sidebar, under **Admin**, select **AI gateway**.
2. Select the **Keys** tab.
3. Select **Add key**.

   ![The Keys tab listing the stored keys, with the Add key button highlighted.](../../images/admin/add-an-ai-key-1.png)

4. Enter a **Name**. Optionally, add a **Note** about where the key comes from (never the key itself).
5. In **What it is for**, choose the kind: **Anthropic API key (pool)**, **Claude through a cloud provider**, **Another AI provider**, **Mobbin (design inspiration)** or **Other**.
6. Paste the key into **Secret value**.
7. Select **Save key**, then select **Save key** again in the confirm box.

   ![The Add a key panel filled in, with the secret value hidden as dots and the Save key button highlighted.](../../images/admin/add-an-ai-key-2.png)

**Result:** PathCreators says "Saved <name>. It is stored encrypted and can't be shown again. Pick it when you add an upstream." The key is listed as **In use**, version 1, and **Not used by an upstream** until you [add an upstream](add-an-ai-upstream.md) with it.

![The confirmation: Saved guide-admin-demo-key. It is stored encrypted and can't be shown again.](../../images/admin/add-an-ai-key-3.png)

Nobody can read a key back, not even admins. To change a key, [rotate it](rotate-or-retire-a-key.md).

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| "Give the key a short name, for example anthropic-key-2." | **Name** is empty. | Enter a name. |
| "Paste the key." | **Secret value** is empty. | Paste the key. |
| "The secret looks too short: paste the whole key (8 characters or more)." | Part of the key is missing. | Copy the whole key from the provider again. |
| "A key with this name already exists. Rotate it instead, or pick a new name." | The name is taken. | [Rotate the existing key](rotate-or-retire-a-key.md), or use another name. |
| "Keys can't be stored on this server yet: its master key is missing. Ask the platform team." | The server isn't set up to encrypt keys. | Ask the platform team. |

## Related

- [How to add an AI upstream](add-an-ai-upstream.md)
- [How to rotate or retire a key](rotate-or-retire-a-key.md)
- [Tutorial: Set up PathCreators for your organisation's events](../../tutorials/admin.md)
