# Limits and timings

The numbers PathCreators works by: how long links last, how many tries you get, and how big things can be. These are the standard settings; FaithTech can change some of them for a platform. "An hour" means a rolling hour.

## Invite links

Single-use [invite links](../glossary.md#invite-link) from an organiser or admin.

| What | Limit | Notes |
| --- | --- | --- |
| Setup link lifetime | 7 days by default; the organiser picks 1 to 30 <!-- backend/src/pathcreators/security/invites/service.py:53; backend/src/pathcreators/security/invites/service.py:54; backend/src/pathcreators/security/invites/schemas.py:26 --> | Shown on the link page: "This link works once, until …" <!-- frontend/src/features/invites/InvitePage.tsx:192 --> |
| Reset link lifetime | 24 hours <!-- backend/src/pathcreators/security/invites/service.py:55 --> | A new reset link for the same address replaces the earlier one. <!-- backend/src/pathcreators/security/invites/service.py:284 --> |
| Uses per link | 1 <!-- backend/src/pathcreators/security/invites/service.py:507 --> | Of two people opening one link at once, only one gets it. |
| Refused tries before a link stops working | 5 <!-- backend/src/pathcreators/security/invites/service.py:637 --> | Tries with an address that already has an account, or the wrong address on a locked link. |
| Links made at once | 1 to 50 <!-- backend/src/pathcreators/security/invites/service.py:56; backend/src/pathcreators/security/invites/service.py:175 --> | A link locked to an email address is made one at a time. <!-- backend/src/pathcreators/security/invites/service.py:185 --> |
| **Organiser** links | Must be locked to an email address <!-- backend/src/pathcreators/security/invites/service.py:180 --> | Only admins make them. <!-- backend/src/pathcreators/security/invites/router.py:206 --> |
| Admin role by link | Never <!-- backend/src/pathcreators/security/invites/service.py:165 --> | Admins are granted with a command. |

See [Invite links and accounts](../explanation/invite-links-and-accounts.md).

## Team invites

A team leader's [team invites](../glossary.md#team-invite) to join a team. Different from invite links.

| What | Limit |
| --- | --- |
| Email invite lifetime | 7 days, and never past the event's start <!-- backend/src/pathcreators/domain/teams/settings.py:22 (168 hours); backend/src/pathcreators/domain/teams/service.py:506 --> |
| Join link lifetime | 7 days, and never past the event's start <!-- backend/src/pathcreators/domain/teams/settings.py:23 (168 hours); backend/src/pathcreators/domain/teams/service.py:506 --> |
| Open email invites per team | 30 <!-- backend/src/pathcreators/domain/teams/service.py:477 --> |
| Email invites per team per day | 50 <!-- backend/src/pathcreators/domain/teams/service.py:479 --> |

## Sign-in

| What | Limit | What you see when you reach it |
| --- | --- | --- |
| Email code and link lifetime | 15 minutes, one use for both <!-- backend/src/pathcreators/security/auth/settings.py:17; backend/src/pathcreators/security/auth/settings.py:36 --> | "That code didn't work. Check it, or send a new email. Codes work once, for 15 minutes." <!-- frontend/src/features/auth/api.ts:92 --> |
| Sign-in emails to one address from one network | 5 an hour <!-- backend/src/pathcreators/security/auth/settings.py:43; backend/src/pathcreators/security/auth/settings.py:42 (window 3600 s) --> | Nothing: no new email arrives. <!-- backend/src/pathcreators/security/auth/email_provider.py:131 --> |
| Sign-in emails to one address in all | 20 an hour <!-- backend/src/pathcreators/security/auth/settings.py:45 --> | Nothing: no new email arrives. |
| Code tries for one address, from one network | 5 an hour <!-- backend/src/pathcreators/security/auth/settings.py:50 --> | "Too many codes were tried for this address. Open the link in the email instead, or try again in an hour." <!-- frontend/src/features/auth/api.ts:94 --> |
| Code tries for one address in all | 20 an hour <!-- backend/src/pathcreators/security/auth/settings.py:52 --> | The same message. |
| Wrong codes for one email | 10; then that code stops working, its link still works <!-- backend/src/pathcreators/security/auth/settings.py:38 --> | "That code didn't work…" |
| Password tries for one address, from one network | 10 an hour <!-- backend/src/pathcreators/security/passwords/settings.py:16 --> | "Too many tries for this address. Wait a few minutes, then try again, or sign in with an email link instead." <!-- frontend/src/features/auth/SignInMethods.tsx:95 --> |
| Password tries for one address in all | 30 an hour <!-- backend/src/pathcreators/security/passwords/settings.py:18 --> | The same message. |
| Password tries from one network | 3,000 an hour <!-- backend/src/pathcreators/security/passwords/settings.py:21; backend/src/pathcreators/security/passwords/router.py:67 --> | The same message. Sized for a whole venue on one Wi-Fi. |
| Sign-in requests from one network | 1,000 an hour <!-- backend/src/pathcreators/security/auth/settings.py:47 --> | "Too many tries from this network. Wait a few minutes, then try again." <!-- frontend/src/features/auth/api.ts:90 --> |
| Code, link and invite tries from one network | 3,000 an hour <!-- backend/src/pathcreators/security/auth/settings.py:54; backend/src/pathcreators/security/auth/email_provider.py:186; backend/src/pathcreators/security/invites/router.py:325 --> | The same message. Sized for a whole venue on one Wi-Fi. |
| Staying signed in | Until 7 days without using PathCreators, or 30 days at most <!-- backend/src/pathcreators/security/auth/settings.py:58; backend/src/pathcreators/security/auth/settings.py:59 --> | You're asked to sign in again. |

See [How to sign in](../getting-started/sign-in.md#if-something-goes-wrong).

## Passwords

| Rule | Message |
| --- | --- |
| 12 to 128 characters; spaces count <!-- backend/src/pathcreators/security/passwords/policy.py:19; backend/src/pathcreators/security/passwords/policy.py:20 --> | "Use at least 12 characters. A few words you'll remember work well." / "Use 128 characters or fewer." <!-- backend/src/pathcreators/security/passwords/policy.py:47; backend/src/pathcreators/security/passwords/policy.py:49 --> |
| Not your email address, or the part before the @ | "Don't use your email address as your password." <!-- backend/src/pathcreators/security/passwords/policy.py:54 --> |
| Not a common password, or one character repeated | "That password is too easy to guess. Try a few words you'll remember." <!-- backend/src/pathcreators/security/passwords/policy.py:56 --> |

There are no rules about capitals, digits or symbols, and passwords don't expire.

## Creator and `creator login`

| What | Limit | Notes |
| --- | --- | --- |
| Code from `creator login` | 10 minutes <!-- backend/src/pathcreators/security/device/settings.py:41 --> | Then: "That code has expired. Run creator login again in your terminal to get a new one." <!-- backend/src/pathcreators/security/device/router.py:125 --> |
| Code lookups per person | 30 an hour <!-- backend/src/pathcreators/security/device/settings.py:50 --> | "Too many codes tried. Wait a while, then run creator login again for a fresh code." <!-- backend/src/pathcreators/security/device/router.py:445 --> |
| Computers per builder per team | 5 <!-- backend/src/pathcreators/security/device/settings.py:61 --> | A 6th sign-in signs out the oldest computer. <!-- backend/src/pathcreators/security/device/service.py:503 --> |
| New sign-ins after AI access closes | None <!-- backend/src/pathcreators/security/device/service.py:260 --> | "… is over, so its AI access has ended." <!-- frontend/src/features/device/DevicePage.tsx:253 --> |
| Sign-ins after AI access closes | Work 1 more hour for checks only, then end <!-- backend/src/pathcreators/security/device/settings.py:57 --> | Builders are signed out an hour after the close. <!-- backend/src/pathcreators/event_close/jobs.py:52 --> |
| Signing a computer out, pausing AI, quota changes | Reach every builder within a minute <!-- infra/helm/pathcreators/values.yaml:288 (45 s cache, app default 10 s at backend/src/pathcreators/security/device/settings.py:64); backend/src/pathcreators/gateway/quota/settings.py:39 --> | Usually within seconds. <!-- infra/helm/pathcreators/values.yaml:279 (Redis invalidation reaches every gateway at once) --> |

## Events and teams

| What | Limit | Notes |
| --- | --- | --- |
| Teams per event | 1 to 1,000 (form suggests 20) <!-- backend/src/pathcreators/domain/events/validation.py:32; backend/src/pathcreators/domain/events/validation.py:161; frontend/src/features/events/form.ts:171 --> | Only approved teams count. <!-- backend/src/pathcreators/domain/teams/approval.py:23 --> |
| People per team | 1 to 20 (form suggests 6) <!-- backend/src/pathcreators/domain/events/validation.py:33; backend/src/pathcreators/domain/events/validation.py:162; frontend/src/features/events/form.ts:172 --> | Includes the leader. No separate limit on builders. <!-- backend/src/pathcreators/domain/teams/service.py:540 --> |
| Event name | 120 characters <!-- backend/src/pathcreators/domain/events/models.py:46; backend/src/pathcreators/domain/events/validation.py:113 --> | |
| Team name | 80 characters <!-- backend/src/pathcreators/domain/teams/models.py:61; backend/src/pathcreators/domain/teams/service.py:100 --> | |
| Event length | Up to 31 days <!-- backend/src/pathcreators/domain/events/validation.py:38; backend/src/pathcreators/domain/events/validation.py:122 --> | |
| Registering, inviting, joining, leaving, changing who builds, the intake | Until the event starts <!-- backend/src/pathcreators/domain/teams/service.py:6; backend/src/pathcreators/domain/teams/service.py:88; backend/src/pathcreators/domain/intake/service.py:167 --> | |
| Handing over leadership | Until the event ends <!-- backend/src/pathcreators/domain/teams/service.py:932; frontend/src/features/team-page/sections/members.tsx:250 --> | |
| Approving or rejecting a team | Until the event ends <!-- backend/src/pathcreators/domain/teams/approval.py:163 --> | |
| Event times, time zone and default budgets | Locked once AI access opens <!-- backend/src/pathcreators/domain/events/service.py:52; backend/src/pathcreators/domain/events/service.py:99 --> | Name, team limits, spend cap and approval setting stay editable. Only an admin can raise the spend cap then. <!-- backend/src/pathcreators/domain/events/service.py:47; backend/src/pathcreators/domain/events/service.py:266 --> |
| Intake reminder emails | 7 and 2 days before the event <!-- backend/src/pathcreators/domain/intake_summary/settings.py:17 --> | Automatic. |

## AI access window

The [access window](../glossary.md#access-window) is when builders can use Claude Code through PathCreators.

| Rule | Limit | Message |
| --- | --- | --- |
| Earliest opening | 7 days before the event starts <!-- backend/src/pathcreators/domain/events/validation.py:39 --> | "AI access can open at most 7 days before the event starts." <!-- backend/src/pathcreators/domain/events/validation.py:137 --> |
| Shortest window | 1 hour <!-- backend/src/pathcreators/domain/events/validation.py:40 --> | "AI access has to stay open for at least 1 hour." <!-- backend/src/pathcreators/domain/events/validation.py:149 --> |
| Closing time when you set up the event | By the event's end | "AI access has to close by the time the event ends." <!-- backend/src/pathcreators/domain/events/validation.py:153 --> |
| Latest closing when you keep it open longer | 24 hours after the event ends <!-- backend/src/pathcreators/domain/events/window.py:63; backend/src/pathcreators/security/device/settings.py:68 --> | "AI access can stay open at most 24 hours after the event ends, because builders' sign-ins run out then. Pick an earlier time." <!-- backend/src/pathcreators/domain/events/validation.py:157 --> |
| Close reminders to every member | The day before (for windows of a day or longer) and 1 hour before <!-- backend/src/pathcreators/event_close/reminders.py:55; backend/src/pathcreators/event_close/reminders.py:56; backend/src/pathcreators/event_close/reminders.py:120 --> | |
| Builders signed out, repositories read-only | 1 hour after AI access closes <!-- backend/src/pathcreators/security/device/settings.py:57; backend/src/pathcreators/event_close/jobs.py:52; backend/src/pathcreators/orchestrator/framework/close.py:277 --> | |

See [AI budget and access window](../explanation/ai-budget-and-access-window.md).

## AI budget per team

Set per event in the event form; the [AI budget](../glossary.md#ai-budget) is shared by the whole team for the whole event.

| What | Form suggests | Allowed | Notes |
| --- | --- | --- | --- |
| AI tokens per team | 2,000,000 <!-- frontend/src/features/events/form.ts:173 --> | 0 to 10,000,000,000 <!-- backend/src/pathcreators/domain/events/validation.py:34 --> | 0 turns AI off. Cache reads don't count. <!-- backend/src/pathcreators/gateway/quota/models.py:11; backend/src/pathcreators/gateway/quota/service.py:108 --> |
| AI requests per team | 2,000 <!-- frontend/src/features/events/form.ts:174 --> | 0 to 10,000,000 <!-- backend/src/pathcreators/domain/events/validation.py:35 --> | |
| Design searches per team | 200 <!-- frontend/src/features/events/form.ts:175 --> | 0 to 1,000,000 <!-- backend/src/pathcreators/domain/events/validation.py:36 --> | Also 10 a minute per team. <!-- backend/src/pathcreators/design_gateway/settings.py:22 --> |
| Spend cap per team (US dollars) | 50 <!-- frontend/src/features/events/form.ts:176 --> | 1 to 100,000 <!-- backend/src/pathcreators/domain/events/validation.py:37; backend/src/pathcreators/domain/events/validation.py:192 --> | Pays hosting, database and builds first; the rest is the AI budget, at least $1. <!-- backend/src/pathcreators/spend/settings.py:20 --> |
| AI requests per minute per team | 120 (bursts of 60) <!-- backend/src/pathcreators/gateway/quota/settings.py:15; backend/src/pathcreators/gateway/quota/settings.py:17 --> | | Claude Code waits and retries by itself. <!-- backend/src/pathcreators/gateway/quota/settings.py:41 --> |
| AI requests running at once per team | 12 <!-- backend/src/pathcreators/gateway/quota/settings.py:19 --> | | Claude Code retries by itself. <!-- backend/src/pathcreators/gateway/proxy/errors.py:7 --> |
| Warning | At 80% of the closest limit <!-- backend/src/pathcreators/gateway/quota/views.py:29; backend/src/pathcreators/alerts/models.py:66 --> | Team page, alerts to organisers |
| Pause | At 100% of the closest limit <!-- backend/src/pathcreators/gateway/quota/views.py:40 --> | AI pauses for the whole team. |

## Help requests

| What | Limit |
| --- | --- |
| Message | 2,000 characters, optional <!-- backend/src/pathcreators/help/models.py:31; backend/src/pathcreators/help/schemas.py:23 --> |
| Requests per person | 5 an hour <!-- backend/src/pathcreators/help/settings.py:24; backend/src/pathcreators/help/settings.py:25 --> |
| `creator doctor --send` report | 64 KB <!-- backend/src/pathcreators/help/settings.py:26 (64,000 bytes) --> |
| Kept for | 30 days after the event <!-- backend/src/pathcreators/help/settings.py:27; backend/src/pathcreators/help/retention.py:41 --> |

## Hosting and after the event

| What | Limit |
| --- | --- |
| Team database size | 1 GB. Flagged at 80%, read-only at 100%, stopped at 120% <!-- backend/src/pathcreators/integrations/teams_database/settings.py:34 (1024 MB); backend/src/pathcreators/integrations/teams_database/admin.py:95; backend/src/pathcreators/integrations/teams_database/admin.py:96; backend/src/pathcreators/integrations/teams_database/admin.py:97 --> |
| Database connections per team | 3; each query at most 30 seconds <!-- backend/src/pathcreators/integrations/teams_database/settings.py:24; backend/src/pathcreators/integrations/teams_database/settings.py:26 --> |
| App removed | 14 days after the event <!-- backend/src/pathcreators/close_policy/settings.py:30 --> |
| Database and its copy deleted | 30 days after the event <!-- backend/src/pathcreators/close_policy/settings.py:32; backend/src/pathcreators/orchestrator/framework/close.py:24 --> |
| Leader can move the repository to their own GitHub | For 30 days; the move waits 24 hours so the team can cancel <!-- backend/src/pathcreators/close_policy/settings.py:27; backend/src/pathcreators/team_close/settings.py:38 --> |
| Database copy download link | Works once, for 10 minutes; ask for a new one any time <!-- backend/src/pathcreators/team_close/settings.py:36 --> |
| Intake answers deleted | 30 days after the event ends; support needs as soon as it ends <!-- backend/src/pathcreators/privacy/settings.py:47; backend/src/pathcreators/privacy/settings.py:46; backend/src/pathcreators/privacy/personal_data.py:114 --> |

"After the event" counts from the event's end, or from when AI access closed if that was later. <!-- backend/src/pathcreators/orchestrator/framework/close.py:289 --> See [How a build night works](../explanation/how-a-build-night-works.md#7-close-out).

## Your account and data

| What | Limit |
| --- | --- |
| Your name | 100 characters <!-- backend/src/pathcreators/domain/users/models.py:30; frontend/src/features/auth/api.ts:98 --> |
| Download my data | 3 times an hour <!-- backend/src/pathcreators/privacy/settings.py:53; backend/src/pathcreators/api/privacy.py:90 --> |
| Code to delete your account | 15 minutes, one use <!-- backend/src/pathcreators/security/auth/settings.py:36; backend/src/pathcreators/api/privacy.py:155; frontend/src/features/privacy/YourDataSection.tsx:187 --> |

## Related

- [Roles and permissions](roles-and-permissions.md)
- [Statuses and badges](statuses-and-badges.md)
- [Glossary](../glossary.md#glossary)
