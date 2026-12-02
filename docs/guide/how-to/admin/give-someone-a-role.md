# How to give someone a role

Make someone an [organiser](../../glossary.md#organiser) (the **Organiser** role) of every event or one event, or a FaithTech [admin](../../glossary.md#admin), from the **People and roles** page. You can also take a role away there.

**Who can do this:** admins.

## Before you start

- Have the email address the person signs in with. They don't need an account yet: one is made when you give the role, and it becomes theirs the first time they sign in with that address.
- Someone new who should get a password straight away needs an **Organiser** invite link instead. See [How to invite an organiser](invite-an-organiser.md).

## Steps

1. In the sidebar, under **Admin**, select **People and roles**. People with a role come first; search by name or email to find anyone else.
2. Select **Give someone a role**.

   ![The People and roles page with the Give someone a role button highlighted, and a search for three throwaway accounts.](../../images/admin/give-someone-a-role-1.png)

3. In **Email address**, type their address.
4. In **Role**, choose **Organiser** or **FaithTech admin**.
5. For **Organiser**, in **Event**, choose **Every event** or one event. An organiser of every event also manages events made later. For an admin, type their address again where the dialog asks you to confirm.
6. Select **Give role**.

   ![The Give someone a role dialog with an address, Organiser and Every event chosen, and Give role highlighted.](../../images/admin/give-someone-a-role-2.png)

**Result:** you see "… is now an organiser" (or "… is now a FaithTech admin"), and the person's row shows the role. They have it the next time they load a page: an organiser sees **Console** and **Events** in the sidebar, an admin also sees **AI gateway**, **People and roles** and **System status**. The change is in the [audit log](../organiser/read-the-audit-log.md).

![The person's row with the Organiser · every event badge and Never under Last sign-in.](../../images/admin/give-someone-a-role-3.png)

## When their password may not be theirs

An account set up through an invite link has a password chosen by whoever held the link. The same goes for a password set through an organiser's reset link. The page marks such an account **Address not proven** and refuses the role, so it can't go to the wrong person. The message says why:

- Set up through an invite link: "… has a password someone else may know: it was set through an invite link, and nobody has proved the address by email yet. A role given now could go to whoever set it. Ask them to sign in with an email link or code first, then try again. Or choose "Remove password and give role": …"
- Password set through an organiser's reset link: "…'s password was set through an organiser's reset link, so whoever used that link may know it, and a role given now could go to them. Signing in by email won't change that. Choose "Remove password and give role": …"

Choose one:

- **Ask them to sign in by email first**, then give the role again. This works only for an invite-link password. For a reset-link password, remove the password, or make them a new [reset link](make-a-password-reset-link.md) and try again once they've set a new password.
- **Remove its password and give the role now.** Tick **Remove its password and sign it out everywhere, then give the role**, type their address to confirm, then select **Remove password and give role**. Their sessions, Creator sign-ins and open invite links end too. They sign in by email next time, and can ask you for a [reset link](make-a-password-reset-link.md) if they want a password again.

![The refusal in the dialog, with the remove-password box ticked, the address typed and Remove password and give role highlighted.](../../images/admin/give-someone-a-role-4.png)

## Take a role away

1. On the person's row, select **…**.
2. Select **Remove** and the role, for example **Remove Organiser · every event**.

   ![The row's menu with Remove Organiser · every event highlighted.](../../images/admin/give-someone-a-role-5.png)

3. Select **Remove role**. To remove an admin, type their address first.

   ![The confirmation: they stop seeing that event in the console straight away, with Remove role highlighted.](../../images/admin/give-someone-a-role-6.png)

You can't remove your own admin role, and PathCreators always keeps at least one admin.

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| "Enter the email address they sign in with." | **Email address** is empty. | Type their address. |
| "That doesn't look like an email address. Check it and try again." | The address has a typo. | Fix it. |
| "… has a password someone else may know: …" or "…'s password was set through an organiser's reset link, …" | Nobody has proved the address, or an organiser's reset link set the password. | See [When their password may not be theirs](#when-their-password-may-not-be-theirs). |
| "… already had that role. Nothing changed." | They have it already. | Nothing to do. |
| "That would leave PathCreators with no FaithTech admin. Make someone else an admin first." | They are the last admin. | Give another person the admin role first. |
| "You can't remove your own admin role. Ask another FaithTech admin to do it." | Admins can't remove themselves. | Ask another admin. |
| "We can't find that event. It may have been deleted." | The event you chose no longer exists. | Close the dialog and choose again. |
| "They don't have that role any more. Nothing changed." | Someone removed it a moment before you. | Nothing to do. |

## Related

- [How to give someone a role from the command line](grant-a-role-from-the-command-line.md), for the platform team
- [How to invite an organiser](invite-an-organiser.md)
- [Roles and permissions](../../reference/roles-and-permissions.md)
- [Invite links and accounts](../../explanation/invite-links-and-accounts.md)
