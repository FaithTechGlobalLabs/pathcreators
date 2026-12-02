# How to make a password reset link for someone

Make a [reset link](../../glossary.md#reset-link) when someone with an account forgot their password. PathCreators doesn't email password resets: you make the link and send it to them privately.

**Who can do this:** admins, for any account. [Organisers](../../glossary.md#organiser) can make one in the same section for someone taking part in an event they run, but not for an organiser or an admin.

## Before you start

- Have the email address the person signs in with.
- Someone who can still get email can sign in with **Email me a link or code** instead, with no link from you. See [Sign in](../../getting-started/sign-in.md).

## Steps in the console

1. In the sidebar, select **Console** > **Invite people**.
2. Under **Reset someone's password**, enter **The email address they sign in with**.
3. Select **Make a reset link**.

   ![The Reset someone's password section with an email address entered and the Make a reset link button highlighted.](../../images/admin/make-a-password-reset-link-1.png)

4. Select **Copy link** and paste the link into a private message to them.

   ![A new reset link shown once, with its token hidden here, a Copy link button and the time it stops working.](../../images/admin/make-a-password-reset-link-2.png)

5. Select **I've copied it**.

**Result:** the link works once, for 24 hours. When they open it, they choose a new password, and they are signed out everywhere else. Only the newest reset link for an address works: making a new one stops the earlier one.

## Steps on the command line

Use this if you can't reach the console.

1. Make the link.

   Locally, from the `backend` folder:

   ```sh
   uv run python -m pathcreators.domain.users invite --reset --email maya@example.org
   ```

   On the server:

   ```sh
   kubectl -n pathcreators-system exec deploy/pathcreators-api -- \
     python -m pathcreators.domain.users invite --reset --email maya@example.org
   ```

2. Copy the link from the answer and send it to them privately. The answer looks like this (token hidden here):

   ```text
   Reset link for maya@example.org. It works once, until 2026-12-03 14:27 UTC, and signs them out everywhere else.
   It is shown only now. Send it to them privately:
   https://<your PathCreators address>/invite#token=…
   ```

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| "Add the email address they sign in with." | The address is empty or not an address. | Enter the address they sign in with. |
| "There's no participant of this event with that address. Check the address they sign in with, or ask a FaithTech admin." | (Organisers) The person isn't taking part in the event chosen at the top right, also takes part in an event you don't run, or has an organiser or admin role. | Check the event and the address, or ask an admin to make the link. |
| "There's no account for that address. Make a setup link for them instead." | Nobody has an account with that address. | Check the spelling, or make them an invite link: [organiser](invite-an-organiser.md) or [participant](../organiser/make-invite-links.md). |
| "That account has been turned off, so it can't get a reset link." | The account was turned off, so nobody can sign in to it. | Ask the platform team. |
| "A reset link needs --email: the address the person signs in with." | On the command line, `--email` is missing. | Add `--email` and the address. |
| They say the link doesn't work | It was used, it's older than 24 hours, or you made a newer one. | Make a new reset link. |

## Related

- [How to give someone a role from the command line](grant-a-role-from-the-command-line.md)
- [Invite links and accounts](../../explanation/invite-links-and-accounts.md)
- [Your account](../../getting-started/your-account.md)
