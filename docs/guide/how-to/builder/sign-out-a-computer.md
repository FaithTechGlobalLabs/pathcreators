# How to sign out a computer

Sign a computer out of Creator from your account when you've finished with it, lost it, or used a borrowed laptop. Its AI access stops straight away.

**Who can do this:** builders, for their own computers

## Before you start

- You're signed in to PathCreators in a browser. It doesn't have to be on the computer you're signing out.

## Steps

1. In the sidebar, select your name, then select **Account**.

   ![The account menu opened from your name at the bottom of the sidebar, with Account highlighted.](../../images/builder/sign-out-a-computer-1.png)

2. Under **Your devices**, find the computer and select **Sign out**.

   ![Your devices: one computer, marked Active, with its program, team and event, when it signed in, and the Sign out button highlighted.](../../images/builder/sign-out-a-computer-2.png)

3. In **Sign out this computer?**, select **Sign it out**.

   ![The Sign out this computer? dialog, saying the computer stops working with Creator straight away, with Sign it out highlighted.](../../images/builder/sign-out-a-computer-3.png)

**Result:** a message says the computer is signed out, and it leaves the list. On that computer, Claude Code can't use your team's AI any more, and `creator whoami` says:

```text
Your sign-in isn't valid any more: it expired, you signed out elsewhere, or
your team changed (for example you are no longer a builder).
Run: creator login
```

To use that computer again, run `creator login` on it.

### On the computer itself

In a terminal on that computer, run:

```text
$ creator sign-out
Signed out. Your builder token was removed from this computer.
Your setup is kept. To sign in again, run: creator login
```

To remove PathCreators from the computer completely, run `creator uninstall`.

## Good to know

- Signing in on another computer signs the first one out. Claude Code on the old one says "PathCreators: you signed in on another computer, so this one was signed out."
- Every sign-in ends by itself when your event's AI access closes. A computer that ended shows **Access ended**.
- An organiser can also sign a computer out. Claude Code then says "PathCreators: an organiser signed this computer out."

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| **No computers connected** | No computer is signed in with your account. | Nothing to do. |
| "Your session has ended. Sign in again, then try once more." | Your browser's sign-in to PathCreators ended. | Sign in again, then repeat the steps. |

## Related

- [How to install Creator and sign in](install-creator-and-sign-in.md)
- [Your account](../../getting-started/your-account.md)
