# Invite links and accounts

PathCreators accounts are tied to an email address. You can sign in with a code we email you, or with a password you chose from an invite link. This page explains how the two fit together, and why some rules may surprise you.

## Two kinds of invitation

- An [**invite link**](../glossary.md#invite-link) (`/invite#token=…`) comes from an organiser or an admin. It sets up an account with a password, or (a [**reset link**](../glossary.md#reset-link)) sets a new password on an account. It doesn't put you on a team.
- A [**team invite**](../glossary.md#team-invite) comes from a team leader: an email invite or a [join link](../glossary.md#join-link) (`/join…`). It puts you on that team. If you don't have an account yet, you sign in first.

Home's **Invite link** box accepts both: paste whichever link you were sent.

## Why links work once

An invite link is as good as a key to a new account. Anyone holding it can use it, and links get forwarded, pasted into group chats and left in inboxes. So each link:

- works **once**: if two people open it at the same moment, only one gets it;
- **expires**: setup links after 7 days by default (up to 30), reset links after 24 hours;
- can be **revoked** by the organiser who made it, from **Console** > **Invite people** (see [How to revoke an unused invite link](../how-to/admin/revoke-an-invite-link.md));
- is shown **only once**, when it's made. PathCreators keeps only a scrambled form of it, so nobody can read it back later, not even an admin.

The secret part of the link sits after `#`, which browsers never send to a server, and the page removes it from the address bar as soon as it opens.

A link that has been used, has expired or was revoked shows the same page, **This link doesn't work**, so the page gives nothing away about which.

## Locked and unlocked links

When an organiser makes a link, they choose:

- **Someone specific (recommended)**: the link is [**locked**](../glossary.md#locked-link) to one email address. The form shows that address with a lock, and refuses any other.
- **Anyone you hand it to**: the link is **unlocked**. Whoever opens it first types an address of their choice.

Links that make someone an organiser (**Organiser** links) are always locked. Unlocked links are handy for handing out at a table, but a forwarded one sets up an account for whoever opens it first.

## Vouched is not verified

PathCreators keeps track of how sure it is ([verified or vouched](../glossary.md#verified-vouched)) that an address belongs to the person using it:

- **Verified by email**: someone proved they can read that inbox, by signing in with a code or link we sent there. This is the strongest proof.
- **Verified by an invite**: an organiser locked a link to the address. That is the organiser's word for it, but the link itself could have been forwarded.
- **Vouched**: someone used an unlocked link and typed the address themselves. Nobody has checked it. A reset link never verifies an address either.

Vouched is enough to take part: register a team, join one, build. It's never treated as proof that the address is yours. Before an admin gives such an account a role, its owner must sign in by email once, or the admin removes its password first. An account whose password was set through an organiser's reset link is treated the same way, because the organiser may know that password: there, only removing the password helps. See [How to give someone a role](../how-to/admin/give-someone-a-role.md#when-their-password-may-not-be-theirs).

## Why an email sign-in can remove an invite password

Suppose someone opens an unlocked link and types *your* email address. They now have an account under your address, with a password they chose. They can't read your email, but they could use the account until you notice.

So until an address has been proven by email, an account set up from an invite link is provisional. The first time anyone signs in to it with an emailed code or link, which proves they own the inbox, PathCreators hands the account to them:

- the password set through the invite link is **removed**;
- **everyone else** signed in to the account is signed out, including computers signed in to Creator;
- any open invite or reset link for the address stops working;
- the address becomes verified by email.

The account keeps its roles, teams and intake answers. If you find yourself on a team you don't know, you can leave it.

This happens even when you set the password yourself, because PathCreators can't tell you apart from someone who used your address. Your account page explains what happened:

![This account is yours now: the password set through the invite link was removed and everyone else using the account was signed out.](../images/shared/invite-links-and-accounts-1.png)

If you'd like a password again, ask for a reset link. It only has to happen once per account.

## Reset links

There is no "email me a new password". A reset link is the only way to set the password of an existing account. An organiser can make one for someone taking part in their event, and an admin for anyone, from **Console** > **Invite people** (admins also from the command line). See [How to make a password reset link](../how-to/admin/make-a-password-reset-link.md). A new reset link for an address replaces any earlier one. Using it signs you out everywhere else.

If you're locked out and in a hurry, you don't need a reset: sign in with an email code. That works for every account.

## A setup link never takes over an account

If your address already has an account, a setup link refuses with "There's already an account for this address." This stops a link from being used to take over an existing account. Sign in instead.

## Related

- [How to open an invite link](../getting-started/open-an-invite-link.md)
- [How to sign in](../getting-started/sign-in.md)
- [Limits and timings: invite links](../reference/limits-and-timings.md#invite-links)
