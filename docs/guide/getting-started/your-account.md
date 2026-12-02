# How to manage your account

Change your name, sign a computer out of Creator, download your data or delete your account, all from your account page.

**Who can do this:** anyone with a PathCreators account

To open the account page, select your name at the bottom of the sidebar, then **Account**. The page has five sections: **Profile**, **Sign-in and security**, **Your devices**, **Your data** and **Danger zone**.

## Change your name

Your team and your event's [organisers](../glossary.md#organiser) see this name.

1. In the account menu, select **Account**.
2. Under **Profile**, in **Your name**, enter your name (up to 100 characters).
3. Select **Save name**. It only works once the name has changed.

![The Profile section with Your name, your roles and Save name.](../images/shared/your-account-1.png)

**Result:** you see "Name saved". Your team sees the new name.

**Roles** under your name lists the roles your account holds across PathCreators, such as **Participant**, **Organiser** or **FaithTech admin**, and your role on your team, such as **Builder on Lamplight**. See [Roles and permissions](../reference/roles-and-permissions.md).

**Sign-in and security** says how you can sign in: **Email code or link** is always **On**. **Password** works if you chose one from an [invite link](../glossary.md#invite-link). To change your password, ask for a [reset link](../glossary.md#reset-link): see [If you forgot your password](sign-in.md#if-you-forgot-your-password).

## Sign a computer out of Creator

**Your devices** lists the computers signed in to [Creator](../glossary.md#creator) with your account, with the team, when each signed in and when it was last used. Sign one out if you lost it, lent it, or no longer use it there.

1. In the account menu, select **Account**.
2. Under **Your devices**, next to the computer, select **Sign out**.

   ![Your devices with one computer, Daniel's MacBook Air, marked Active, and its Sign out button.](../images/shared/your-account-2.png)

3. In **Sign out this computer?**, select **Sign it out**.

![The Sign out this computer? dialog with Cancel and Sign it out.](../images/shared/your-account-3.png)

**Result:** you see "… is signed out". That computer stops working with Creator straight away. To use it again, run `creator login` on it.

A computer marked **Access ended** can't be used any more because the event's AI access has ended. If the list says **No computers connected**, you haven't approved a `creator login` yet.

## Download your data

You get one file, `pathcreators-my-data.json`, with everything PathCreators keeps about you: your account, your teams, your intake answers, your GitHub link and the activity log entries about you.

1. In the account menu, select **Account**.
2. Under **Your data**, select **Download my data**.

![The Your data section with Download my data.](../images/shared/your-account-4.png)

**Result:** you see "Your file is downloading" and the file is saved by your browser. You can do this 3 times an hour.

## Delete your account

Deleting takes you off your teams and deletes your intake answers and your sign-ins. It can't be undone. Download your data first if you want a copy.

1. In the account menu, select **Account**.
2. Under **Danger zone**, select **Delete my account**.

   ![The Danger zone section with Delete my account.](../images/shared/your-account-5.png)

3. In **Delete your account?**, select **Email me a code**. We email a 6-digit code to your address.
4. In **6-digit code**, type the code from the email.
5. Select **Delete my account**.

![The Delete your account? dialog: what is deleted, the 6-digit code boxes and Delete my account.](../images/shared/your-account-6.png)

**Result:** the page says **Your account is deleted**. Your repository access ends within a minute. The activity log keeps what you did under "Deleted account". You can sign up again later with the same address; it will be a new account.

![Your account is deleted, with Back to the start.](../images/shared/your-account-7.png)

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| **Before you can delete your account**: "You lead … Make someone else the team leader on the team page first, then delete your account." | You lead a team that has other members. | Open the team page, make someone else the leader, then try again. |
| "You're the only member of … Withdraw the team on the team page first, then delete your account." | You're alone on a team for an event that hasn't started. | Withdraw the team on its team page, then try again. |
| "You're an organiser. Ask a FaithTech admin to hand your events to someone else and remove your event-manager role first." | Organisers can't delete their own account. | Ask an admin. |
| "You're a FaithTech admin. Another admin needs to take your admin role away first, so PathCreators always has someone in charge." | Admins can't delete their own account. | Ask another admin. |
| "That code didn't work. Check it, or send a new email. Codes work once, for 15 minutes." | The code is wrong or too old. | Close the dialog, open it again and select **Email me a code**. |
| "Too many codes were tried. Try again in an hour." | Too many wrong codes. | Wait an hour. |
| "You can download your data 3 times an hour. Try again later." | You downloaded it 3 times in the last hour. | Try again later. |
| "Add a name of 100 characters or fewer." | The name is too long or empty. | Shorten it. |
| "We couldn't load your computers. Check your internet connection, then try again." | The list didn't load. | Select **Try again**. |
| **This account is yours now.** at the top of the page | You signed in by email to an account that was set up from an invite link, so its invite password was removed. | Nothing, unless you want a password: then ask for a reset link. [Why](../explanation/invite-links-and-accounts.md#why-an-email-sign-in-can-remove-an-invite-password). |

The email with the deletion code has the subject "Your code to delete your PathCreators account". If you didn't ask for it, ignore it: nothing is deleted without the code.

## Related

- [How to sign in](sign-in.md)
- [Roles and permissions](../reference/roles-and-permissions.md)
- [Limits and timings](../reference/limits-and-timings.md#your-account-and-data)
