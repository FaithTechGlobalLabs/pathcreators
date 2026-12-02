# How to revoke an unused invite link

Revoke an [invite link](../../glossary.md#invite-link) that was lost, sent to the wrong person, or is no longer needed, so nobody can use it.

**Who can do this:** admins (any link), and [organisers](../../glossary.md#organiser) (participant links for the events they run).

## Before you start

- Know who the link was for. **Open links** lists each link by its email address, or "Anyone with the link" for unlocked links. It never shows the link itself.

## Steps

1. In the sidebar, select **Console** > **Invite people**.
2. Under **Open links**, find the link. Each row shows the address, the role, the event, when it stops working and who made it.
3. Select **Revoke** next to it.

   ![The Open links list with an Organiser link for guide-admin-organiser@example.org and its Revoke button highlighted.](../../images/admin/revoke-an-invite-link-1.png)

4. Select **Revoke the link**.

   ![The Revoke this link? box, which says the person can't use it to set up an account any more, with Revoke the link highlighted.](../../images/admin/revoke-an-invite-link-2.png)

**Result:** the link stops working at once and leaves **Open links**. Anyone who already set up an account with it keeps that account. To invite the same person again, make a new link.

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| The link isn't under **Open links** | It was used already, or someone revoked it. Used links can't be revoked. | If the wrong person used it, see [Invite links and accounts](../../explanation/invite-links-and-accounts.md): the owner of the address takes the account back by signing in by email. |
| Several links say "Anyone with the link" | Unlocked links don't name anyone. | Tell them apart by event, end date and **made by**. |
| "We couldn't reach PathCreators. Check your internet connection, then try again." | The page lost its connection. | Check your connection and select **Revoke** again. |

## Related

- [How to invite an organiser](invite-an-organiser.md)
- [How to make invite links for people](../organiser/make-invite-links.md)
- [How to read the audit log](../organiser/read-the-audit-log.md): every link made, revoked and used is recorded
