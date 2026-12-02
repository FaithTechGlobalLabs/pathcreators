# How to invite an organiser

Make an **Organiser** [invite link](../../glossary.md#invite-link) when someone new will run events as an [organiser](../../glossary.md#organiser) and doesn't have a PathCreators account yet.

**Who can do this:** admins.

## Before you start

- Have the email address the organiser will sign in with.
- Decide whether they run one event or every event. Only organisers of every event can create events; an organiser of one event can run it but not create it.
- If they already have an account, don't make a link: [give them the role from the command line](grant-a-role-from-the-command-line.md).

## Steps

This uses the same **Invite people** form organisers use for participants ([How to make invite links for people](../organiser/make-invite-links.md)), with the **Organiser** role.

1. In the sidebar, select **Console** > **Invite people**.
2. In **They join as**, choose **Organiser**.
3. Enter **Their email address**.
4. Under **Event**, choose the event shown, or **Every event**. To pick a different single event, change the event at the top right of the page first.
5. In **The link works for**, choose how long the link works (1 to 30 days).
6. Select **Make the link**.

   ![The Make invite links form with Organiser, an email address and Every event chosen, and the Make the link button highlighted.](../../images/admin/invite-an-organiser-1.png)

7. Select **Copy link** and paste the link into a private message to the organiser.

   ![A new Organiser link shown once, with its token hidden here, a Copy link button and the date it stops working.](../../images/admin/invite-an-organiser-2.png)

**Result:** the link shows under **Open links** until the organiser uses it. When they open it, they choose a password and their account has the **Organiser** role. Select **I've copied them** to make another link.

PathCreators shows a link only once and keeps a scrambled copy. If you lose it, [revoke it](revoke-an-invite-link.md) and make a new one.

## Why an organiser's link is always locked to an email address

**Anyone you hand it to** is greyed out for **Organiser** links: "Not for organisers: their links are always locked to an address." The role lets someone approve teams, pause AI and read every team's details, so it must reach the person you named.

A link can still be forwarded. If someone else uses it, the real owner of the address takes the account back the first time they sign in with an email link or code: the password set through the link is removed and every session ends. More in [Invite links and accounts](../../explanation/invite-links-and-accounts.md).

The admin role is never given with a link. Use [the command line](grant-a-role-from-the-command-line.md) for that.

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| "Add their email address, like maya@example.org." | **Their email address** is empty or not an address. | Enter the address they sign in with. |
| "That address already has an account. Make a password reset link for them instead, or ask them to sign in." | The person already has an account, so a setup link can't make one. | [Give them the role from the command line](grant-a-role-from-the-command-line.md). |
| "We can't find that event." | The event was deleted while the page was open. | Reload the page and choose the event again. |
| The organiser says the link doesn't work | It was used already, revoked, or it expired. | [Revoke it](revoke-an-invite-link.md) if it's still under **Open links**, then make a new one. |

## Related

- [Tutorial: Set up PathCreators for your organisation's events](../../tutorials/admin.md)
- [How to give someone a role from the command line](grant-a-role-from-the-command-line.md)
- [How to make invite links for people](../organiser/make-invite-links.md): the same form, for participant links
- [Roles and permissions](../../reference/roles-and-permissions.md)
