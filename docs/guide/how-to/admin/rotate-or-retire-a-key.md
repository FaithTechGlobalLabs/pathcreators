# How to rotate or retire a key

Rotate a key to replace it with a new one from the provider, for example on a schedule or after a leak. Retire a key you no longer use. Builders keep working while you rotate.

**Who can do this:** [admins](../../glossary.md#admin).

## Before you start

- To rotate: create a new key at the provider, and leave the old one active for now.
- To retire: make sure no enabled upstream uses the key. The **Used by** column on the **Keys** tab shows which upstreams use it.

## Rotate a key

1. In the sidebar, select **AI gateway**, then the **Keys** tab.
2. Select **⋯** next to the key, then **Rotate key…**. (On the **Upstream pool** tab, the upstream's **⋯** menu has the same **Rotate key…**.)
3. Paste the new key into **New key**.
4. Select **Rotate now**.

   ![The Rotate box with its four steps, the new key hidden as dots and the Rotate now button highlighted.](../../images/admin/rotate-or-retire-a-key-1.png)

5. After a few minutes, revoke the old key at the provider.

**Result:** the gateway uses the new key from the next request, within seconds. Requests already running finish normally. The key's **Version** goes up by one and **Last change** says "Rotated …".

## Retire a key

1. On the **Keys** tab, select **⋯** next to the key.
2. Select **Retire…**.
3. Select **Retire**.

   ![The Retire box: the gateway never uses the key again until you restore it, with the Retire button highlighted.](../../images/admin/rotate-or-retire-a-key-2.png)

4. Revoke the key at the provider too.

**Result:** the key's status is **Retired** and the gateway never uses it until you restore it. To use it again, select **⋯** > **Restore…** > **Restore**. Rotate it first if the provider revoked it.

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| **Retire** is greyed out and the box says "It is used by …. Disable those upstreams or give them another key first." | An enabled upstream still uses the key. | Edit those upstreams to use another key, or disable them, then retire. |
| **Rotate now** is greyed out | **New key** is empty. | Paste the new key. |
| "The secret looks too short: paste the whole key (8 characters or more)." | Part of the key is missing. | Copy the whole key from the provider again. |
| Requests fail right after rotating | The new key is wrong, or the provider hasn't activated it yet. | Rotate again with the right key. Keep the old key active at the provider until the new one works. |

## Related

- [How to add an AI provider key](add-an-ai-key.md)
- [How to remove an upstream safely](remove-an-upstream.md)
- [How to read the audit log](../organiser/read-the-audit-log.md): every rotation is recorded
