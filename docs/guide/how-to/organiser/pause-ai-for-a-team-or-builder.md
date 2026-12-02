# How to pause AI for a team or a builder

[Pause AI](../../glossary.md#pause-ai) when a team or one [builder](../../glossary.md#builder) must stop using [Claude](../../glossary.md#claude) now, for example when a sign-in looks shared. Nothing else changes, and you can restore it at any time.

**Who can do this:** [organisers](../../glossary.md#organiser) of the event, and admins.

## Before you start

- The team is approved.
- Pausing lasts for the whole event, even if the person moves to another team. It doesn't take anyone off the team: for that, see [How to remove a member during the event](remove-a-member-during-the-event.md).

## Pause a whole team

1. In the sidebar, select **Console** > **Teams**, then select the team. Its panel opens.
2. Select **More** > **Pause AI…**.

   ![A team's panel with the More menu open, showing Pause AI.](../../images/organiser/pause-ai-for-a-team-or-builder-1.png)

3. Optional: write a **Reason**. Only this event's organisers see it: it is never sent to the builder and never kept in the audit log.
4. Type the team's name in the box under **Type … to confirm**.
5. Select **Pause AI**.

   ![The Pause AI dialog: the builders who lose AI, an optional reason, the team's name typed to confirm, and the red Pause AI button.](../../images/organiser/pause-ai-for-a-team-or-builder-2.png)

**Result:** you see "AI is paused for …" and the team shows **AI paused**. Within seconds, Claude stops answering in each builder's [Creator](../../glossary.md#creator), which tells them their AI is paused and to talk to an organiser.

## Pause one builder

1. In the team's panel, select the **Members** tab.
2. Select **⋯** next to the person, then select **Pause AI for** *their name*.

   ![The Members tab of a team's panel, with one builder's menu open on Pause AI for Ada Leader.](../../images/organiser/pause-ai-for-a-team-or-builder-3.png)

3. Optional: write a **Reason**. You don't type a name for one person.
4. Select **Pause AI**.

**Result:** the person shows **Paused**. The rest of the team carries on.

## Restore AI

1. In the team's panel, select **More** > **Restore AI…**. For one person, on the **Members** tab, select **⋯** next to them, then **Restore AI for** *their name*.
2. Select **Restore AI**.

**Result:** you see "AI is back on for …". Claude works again in Creator within seconds, and the pause's reason is deleted.

You can do the same from the event page: on the **Teams** tab, select **⋯** next to an approved team, then **Pause AI…** or **Restore AI…**. There you see "AI is paused for … Their next prompt says so."

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| **Pause AI** stays greyed out | The typed name doesn't match the team's name exactly. | Type the name as it is shown in bold above the box. |
| "Keep the reason to … characters or fewer." | The reason is too long. | Shorten it. |
| "That person isn't on … any more. Reload the page." | The person left the team. | Reload the page. |

## Related

- [How to open a team and change its AI quota](open-a-team-and-change-its-ai-quota.md)
- [How to close AI access early](close-ai-access-early.md) (for everyone at once)
- Organisers' runbook: [A sign-in looks shared](../../../runbook/support-playbook.md#a-sign-in-looks-shared)
