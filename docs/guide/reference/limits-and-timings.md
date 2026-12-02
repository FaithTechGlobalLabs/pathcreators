# Limits and timings

The numbers PathCreators works by: how long links last, how many tries you get, and how big things can be. These are the standard settings; FaithTech can change some of them for a platform. "An hour" means a rolling hour.

## Invite links

| What | Limit | Notes |
| --- | --- | --- |
| Setup link lifetime | 7 days by default; the organiser picks 1 to 30 | Shown on the link page: "This link works once, until …" |
| Reset link lifetime | 24 hours | A new reset link for the same address replaces the earlier one. |
| Uses per link | 1 | Of two people opening one link at once, only one gets it. |
| Refused tries before a link stops working | 5 | Tries with an address that already has an account, or the wrong address on a locked link. |
| Links made at once | 1 to 50 | A link locked to an email address is made one at a time. |
| Event-organiser links | Must be locked to an email address | Only admins make them. |
| Admin role by link | Never | Admins are granted with a command. |

See [Invite links and accounts](../explanation/invite-links-and-accounts.md).

## Team invites

A team leader's invites to join a team. Different from invite links.

| What | Limit |
| --- | --- |
| Email invite lifetime | 7 days, and never past the event's start |
| Join link lifetime | 7 days, and never past the event's start |
| Open email invites per team | 30 |
| Email invites per team per day | 50 |

## Sign-in

| What | Limit | What you see when you reach it |
| --- | --- | --- |
| Email code and link lifetime | 15 minutes, one use for both | "That code didn't work. Check it, or send a new email. Codes work once, for 15 minutes." |
| Sign-in emails to one address from one network | 5 an hour | Nothing: no new email arrives. |
| Sign-in emails to one address in all | 20 an hour | Nothing: no new email arrives. |
| Code tries for one address, from one network | 5 an hour | "Too many codes were tried for this address. Open the link in the email instead, or try again in an hour." |
| Code tries for one address in all | 20 an hour | The same message. |
| Wrong codes for one email | 10; then that code stops working, its link still works | "That code didn't work…" |
| Password tries for one address, from one network | 10 an hour | "Too many tries for this address. Wait a few minutes, then try again, or sign in with an email link instead." |
| Password tries for one address in all | 30 an hour | The same message. |
| Sign-in requests from one network | 1,000 an hour | "Too many tries from this network. Wait a few minutes, then try again." |
| Code, link, password and invite tries from one network | 3,000 an hour | The same message. Sized for a whole venue on one Wi-Fi. |
| Staying signed in | Until 7 days without using PathCreators, or 30 days at most | You're asked to sign in again. |

See [How to sign in](../getting-started/sign-in.md#if-something-goes-wrong).

## Passwords

| Rule | Message |
| --- | --- |
| 12 to 128 characters; spaces count | "Use at least 12 characters. A few words you'll remember work well." / "Use 128 characters or fewer." |
| Not your email address, or the part before the @ | "Don't use your email address as your password." |
| Not a common password, or one character repeated | "That password is too easy to guess. Try a few words you'll remember." |

There are no rules about capitals, digits or symbols, and passwords don't expire.

## Creator and `creator login`

| What | Limit | Notes |
| --- | --- | --- |
| Code from `creator login` | 10 minutes | Then: "That code has expired. Run creator login again in your terminal to get a new one." |
| Code lookups per person | 30 an hour | "Too many codes tried. Wait a while, then run creator login again for a fresh code." |
| Computers per builder per team | 5 | A 6th sign-in signs out the oldest computer. |
| New sign-ins after AI access closes | None | "… is over, so its AI access has ended." |
| Sign-ins after AI access closes | Work 1 more hour for checks only, then end | Builders are signed out an hour after the close. |
| Signing a computer out, pausing AI, quota changes | Reach every builder within a minute | Usually within seconds. |

## Events and teams

| What | Limit | Notes |
| --- | --- | --- |
| Teams per event | 1 to 1,000 (form suggests 20) | Only approved teams count. |
| People per team | 1 to 20 (form suggests 6) | Includes the leader. No separate limit on builders. |
| Event name | 120 characters | |
| Team name | 80 characters | |
| Event length | Up to 31 days | |
| Registering, inviting, joining, leaving, changing who builds, the intake | Until the event starts | |
| Handing over leadership | Until the event starts (on the team page) | |
| Approving or rejecting a team | Until the event ends | |
| Event times, time zone and default budgets | Locked once AI access opens | Name, team limits, spend cap and approval setting stay editable. Only an admin can raise the spend cap then. |
| Intake reminder emails | 7 and 2 days before the event | Automatic. |

## AI access window

| Rule | Limit | Message |
| --- | --- | --- |
| Earliest opening | 7 days before the event starts | "AI access can open at most 7 days before the event starts." |
| Shortest window | 1 hour | "AI access has to stay open for at least 1 hour." |
| Closing time when you set up the event | By the event's end | "AI access has to close by the time the event ends." |
| Latest closing when you keep it open longer | 24 hours after the event ends | "AI access can stay open at most 24 hours after the event ends, because builders' sign-ins run out then. Pick an earlier time." |
| Close reminders to every member | The day before (for windows over a day) and 1 hour before | |
| Builders signed out, repositories read-only | 1 hour after AI access closes | |

See [AI budget and access window](../explanation/ai-budget-and-access-window.md).

## AI budget per team

Set per event in the event form; shared by the whole team for the whole event.

| What | Form suggests | Allowed | Notes |
| --- | --- | --- | --- |
| AI tokens per team | 2,000,000 | 0 to 10,000,000,000 | 0 turns AI off. Cache reads don't count. |
| AI requests per team | 2,000 | 0 to 10,000,000 | |
| Design searches per team | 200 | 0 to 1,000,000 | Also 10 a minute per team. |
| Spend cap per team (US dollars) | 50 | 1 to 100,000 | Pays hosting, database and builds first; the rest is the AI budget, at least $1. |
| AI requests per minute per team | 120 (bursts of 60) | | Claude Code waits and retries by itself. |
| AI requests running at once per team | 12 | | Claude Code retries by itself. |
| Warning | At 80% of the closest limit | Team page, alerts to organisers |
| Pause | At 100% of the closest limit | AI pauses for the whole team. |

## Help requests

| What | Limit |
| --- | --- |
| Message | 2,000 characters, optional |
| Requests per person | 5 an hour |
| `creator doctor --send` report | 64 KB |
| Kept for | 30 days after the event |

## Hosting and after the event

| What | Limit |
| --- | --- |
| Team database size | 1 GB. Flagged at 80%, read-only at 100%, stopped far over the limit |
| Database connections per team | 3; each query at most 30 seconds |
| App removed | 14 days after the event |
| Database and its copy deleted | 30 days after the event |
| Leader can move the repository to their own GitHub | For 30 days; the move waits 24 hours so the team can cancel |
| Database copy download link | Works once, for 10 minutes; ask for a new one any time |
| Intake answers deleted | 30 days after the event |

"After the event" counts from the event's end, or from when AI access closed if that was later. See [How a build night works](../explanation/how-a-build-night-works.md#7-close-out).

## Your account and data

| What | Limit |
| --- | --- |
| Your name | 100 characters |
| Download my data | 3 times an hour |
| Code to delete your account | 15 minutes, one use |

## Related

- [Roles and permissions](roles-and-permissions.md)
- [Statuses and badges](statuses-and-badges.md)
- [Glossary](../glossary.md)
