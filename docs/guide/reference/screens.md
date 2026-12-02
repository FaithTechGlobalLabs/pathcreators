# Screens

Every page in PathCreators, what it's for and who can open it. Addresses are shown after the PathCreators address, for example `/teams`. Thumbnails are from a computer in the light theme, with the demo data.

## The sidebar

| Group | Labels | Who sees them |
| --- | --- | --- |
| (top) | **Home**, **Your teams** | Everyone signed in |
| **Manage** | **Console** (with its sections **Overview**, **Teams**, **Help**, **Alerts**, **Who is coming**, **Environments**, **Spend**, **Invite people**, **Audit log**, **AI routing**, **Close-out**), **Events** | Organisers and admins |
| **Admin** | **People and roles**, **AI gateway**, **System status** | Admins |

## Before you sign in

| Screen | Address | What it's for | Who | Thumbnail |
| --- | --- | --- | --- | --- |
| Landing page | `/` | What PathCreators is, and **Sign in**. Signed in, the same address is your **Home**. | Anyone | <img src="../images/shared/screens-landing.png" width="240" alt="The landing page: Your build night toolbox, ready before you arrive."> |
| Sign in | `/sign-in` | Sign in with a password, or with a code or link we email you. See [How to sign in](../getting-started/sign-in.md). | Anyone | <img src="../images/shared/screens-sign-in.png" width="240" alt="The sign-in page with the Email me a link or code and Password tabs."> |
| Sign-in link | `/sign-in/link` | Where the link in a sign-in email opens. Shows the address it signs in as, and **Sign in**. | Anyone with a sign-in email | <img src="../images/shared/screens-sign-in-link.png" width="240" alt="The sign-in link page."> |
| Invite link | `/invite` | Set up your account, or choose a new password, from an organiser's link. See [How to open an invite link](../getting-started/open-an-invite-link.md). | Anyone with an invite link | <img src="../images/shared/screens-invite.png" width="240" alt="The Set up your account page."> |
| Join a team | `/join` | Where a team leader's join link or email invite opens: shows the team, then **Join team**. | Anyone with a team invite | <img src="../images/shared/screens-join.png" width="240" alt="The Join a team page."> |
| Your data in PathCreators | `/privacy` | The privacy notice: what PathCreators keeps and for how long. | Anyone | <img src="../images/shared/screens-privacy.png" width="240" alt="The privacy page."> |
| How this was built | `/how-this-was-built` | The story of how PathCreators was built. | Anyone | <img src="../images/shared/screens-build-story.png" width="240" alt="The How this was built page."> |
| Account deleted | `/account-deleted` | Shown after you delete your account. | Anyone | <img src="../images/shared/screens-account-deleted.png" width="240" alt="Your account is deleted."> |

## Everyone signed in

| Screen | Address | What it's for | Who | Thumbnail |
| --- | --- | --- | --- | --- |
| Home | `/` | Your next step, your team's status and shortcuts; for organisers, the events you run. See [Find your way around](../getting-started/find-your-way-around.md). | Everyone | <img src="../images/shared/screens-home.png" width="240" alt="Home for a builder."> |
| Your teams | `/teams` | Every team you're on, with its next step, and **Register a team**. | Everyone | <img src="../images/shared/screens-teams.png" width="240" alt="The Your teams page."> |
| Register a team | `/teams/register/<event>` | Name your team for an event and become its leader. | Anyone not yet on a team for that event, before it starts | <img src="../images/shared/screens-register.png" width="240" alt="The Register a team page."> |
| [Team page](../glossary.md#team-page) | `/teams/<team>` | Everything about one team, in tabs: **Overview** (next step, status, checklist), **Build** (Creator, repository, app, deploys), **Ideas** (team board, design inspiration), **Team** (members, invites, intake), **Help** (help requests), and **Settings** for the leader. **Get help** is at the top. | Team members; organisers and admins of the event | <img src="../images/shared/screens-team-page.png" width="240" alt="The team page Overview tab."> |
| [Intake](../glossary.md#intake) | `/teams/<team>/intake` | A few questions about you, your laptop and your GitHub username, in 5 steps. | Each team member, for themselves | <img src="../images/shared/screens-intake.png" width="240" alt="The intake."> |
| Connect Creator | `/device` | Approve a `creator login` from your terminal by typing its code. | Builders | <img src="../images/shared/screens-device.png" width="240" alt="Connect Creator to your team, with Code from your terminal."> |
| Your account | `/account` | Your name, how you sign in, your computers signed in to Creator, your data, and deleting your account. See [How to manage your account](../getting-started/your-account.md). | Everyone | <img src="../images/shared/screens-account.png" width="240" alt="The Your account page."> |

## Organisers and admins

| Screen | Address | What it's for | Thumbnail |
| --- | --- | --- | --- |
| Events | `/events` | Your events: **Live**, **Upcoming** and **Ended**, and **New event**. | <img src="../images/shared/screens-events.png" width="240" alt="The Events page."> |
| Create an event | `/events/new` | Dates, AI access times, team limits, budgets and the spend cap. Only organisers of every event and admins. | <img src="../images/shared/screens-events-new.png" width="240" alt="The Create an event form."> |
| Event page | `/events/<event>` | One event: its teams (approve, reject, **Pause AI**), AI access controls, spend per team and capacity. | <img src="../images/shared/screens-event.png" width="240" alt="An event page."> |
| Edit event | `/events/<event>/edit` | Change the event. Some fields lock once AI access opens. | <img src="../images/shared/screens-event-edit.png" width="240" alt="The Edit event form."> |
| [Console](../glossary.md#console): Overview | `/console` | How the event is going: what needs you, and what changed lately. Pick the event at the top right. | <img src="../images/shared/screens-console.png" width="240" alt="The console Overview."> |
| Console: Teams | `/console/teams` | Every team's readiness and usage. Open a team to act on it. | <img src="../images/shared/screens-console-teams.png" width="240" alt="The console Teams section."> |
| Console: Help | `/console/help` | Help requests: pick one up, answer it, resolve it. | <img src="../images/shared/screens-console-help.png" width="240" alt="The console Help requests section."> |
| Console: Alerts | `/console/alerts` | Problems PathCreators noticed, and where alerts are sent. | <img src="../images/shared/screens-console-alerts.png" width="240" alt="The console Alerts section."> |
| Console: Who is coming | `/console/people` | Intake answers: who needs a nudge, and the mix of skills and laptops. | <img src="../images/shared/screens-console-people.png" width="240" alt="The console Who is coming section."> |
| Console: Environments | `/console/environments` | Each approved team's hosting space and database, with retry and repair. | <img src="../images/shared/screens-console-environments.png" width="240" alt="The console Team environments section."> |
| Console: Spend | `/console/spend` | What the teams cost: AI so far, and hosting estimated to the end. | <img src="../images/shared/screens-console-spend.png" width="240" alt="The console Spend section."> |
| Console: Invite people | `/console/invites` | Make single-use [invite links](../glossary.md#invite-link) and see open ones, and make password reset links: organisers for the participants of the event, admins for anyone. | <img src="../images/shared/screens-console-invites.png" width="240" alt="The console Invite people section."> |
| Console: Audit log | `/console/audit` | Every change people and PathCreators made, newest first. | <img src="../images/shared/screens-console-audit.png" width="240" alt="The console Audit log section."> |
| Console: AI routing | `/console/routing` | Which AI upstream served each request, and this event's routing. | <img src="../images/shared/screens-console-routing.png" width="240" alt="The console AI upstreams and routing section."> |
| Console: Close-out | `/console/close-out` | After the event: what happened to each team's repository, app and database. | <img src="../images/shared/screens-console-close-out.png" width="240" alt="The console Close-out section."> |

## Admins only

| Screen | Address | What it's for | Thumbnail |
| --- | --- | --- | --- |
| People and roles | `/admin/people` | Who is an organiser or an admin: give a role, take one away, search anyone by name or email. See [How to give someone a role](../how-to/admin/give-someone-a-role.md). | <img src="../images/shared/screens-people.png" width="240" alt="The People and roles page, searched for demo accounts."> |
| AI gateway | `/admin/ai-gateway` | AI upstreams, keys, prices, capacity and the change log, in tabs. | <img src="../images/shared/screens-ai-gateway.png" width="240" alt="The AI gateway page."> |
| System status | `/status` | Whether the API and database are working. Also in the account menu. | <img src="../images/shared/screens-status.png" width="240" alt="The System status page."> |

An address your role can't open shows **You can't open this page**, with **Go home**. An address that doesn't exist shows **Page not found**.

## Related

- [Roles and permissions](roles-and-permissions.md)
- [Statuses and badges](statuses-and-badges.md)
- [Find your way around](../getting-started/find-your-way-around.md)
