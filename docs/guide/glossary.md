# Glossary

The words PathCreators uses, in alphabetical order. Each guide page links a term here the first time it uses it.

### Access window

The time when builders can use Claude through PathCreators, from **AI access opens** to **AI access closes**. Organisers set it on the event, separately from the event's start and end, and can close it early or keep it open longer. See [AI budget and access window](explanation/ai-budget-and-access-window.md#the-access-window).

### Admin

A **FaithTech admin**: runs the platform. Can do everything an organiser can, for every event, plus **People and roles**, the **AI gateway** and **System status**. See [Roles and permissions](reference/roles-and-permissions.md).

### AI budget

What a team may use of Claude for the whole event, shared by everyone on the team. Measured as spend, tokens and requests; the one nearest to running out is the [closest limit](#closest-limit). Its status is **OK**, **Getting close** or **Limit reached**; at 100% AI pauses for the whole team. See [AI budget and access window](explanation/ai-budget-and-access-window.md).

### AI gateway

The part of PathCreators that passes Claude Code's requests to the AI providers, counts them against each team's AI budget and stops them outside the access window. Also the admins' page in the sidebar where they manage its [upstreams](#upstream), [provider keys](#provider-key), model prices and capacity.

### AI quota

The numbers behind a team's [AI budget](#ai-budget): its spend, token and request limits. Every team gets one when it is approved. Organisers change it from the console with **Change AI quota**.

### Approval

An organiser's decision to accept a team for an event (**Approved**) or not (**Not approved**). Approval sets up the team's [environment](#environment).

### Audit log

The list of every change people and PathCreators made, newest first: approvals, pauses, quota changes, removed members, invite links, gateway settings. In the sidebar under **Console** > **Audit log**. See [How to read the audit log](how-to/organiser/read-the-audit-log.md).

### Builder

A team member who builds with Claude Code. Builders tick **I'll build with Creator** on the team page, install [Creator](#creator) and use the team's AI budget.

### Claude

The AI that builders work with. PathCreators gives each team access to Claude, within its AI budget and the access window.

### Claude Code

Anthropic's coding assistant that runs in a terminal. Builders don't install it themselves: [Creator](#creator) starts it, signed in to the team's AI budget.

### Close-out

What happens after AI access closes: builders are signed out, the repository becomes read-only, the database is copied, and later the app and database are removed. Organisers follow it in **Console** > **Close-out**. See [How a build night works](explanation/how-a-build-night-works.md#7-close-out).

### Closest limit

Of a team's three AI measures (spend, tokens, requests), the one it will run out of first.

### Console

The organisers' workspace for one event, in the sidebar under **Console**. Its sections are **Overview**, **Teams**, **Help**, **Alerts**, **Who is coming**, **Environments**, **Spend**, **Invite people**, **Audit log**, **AI routing** and **Close-out**. See [Screens](reference/screens.md).

### Creator

The terminal app builders install on their laptop. It signs them in (`creator login`), gets the team's code (`creator setup`), runs Claude Code through PathCreators, and checks the laptop (`creator doctor`). See [How to install Creator and sign in](how-to/builder/install-creator-and-sign-in.md).

### Deploy

Putting a new version of the team's app online. Every push to the `main` branch of the team's repository deploys it. A deploy is **Not deployed yet**, **Deploying**, **Live** or **Failed**.

### Design inspiration

Real app screens to look at for ideas, searched on the team page or from Claude Code. Each team has a number of design searches for the event.

### Doctor report

The laptop check results that `creator doctor --send` attaches to a help request.

### Environment

A team's [hosting space](#hosting-space), database and [repository](#repository), set up after the team is approved. Organisers see them in **Console** > **Environments**.

### Event

A build night or hackathon in PathCreators, with its dates, access window, team limits and budgets. An event is **Upcoming**, **Live** or **Ended**; whether AI is open shows on its own line, for example **AI open until 18:30** or **AI closed early**.

### Get help

The button at the top of the team page that sends a [help request](#help-request) to the event's organisers. See [How to ask for help](how-to/team-member/ask-for-help.md).

### Help request

A team's request for help, with its status: **Open**, **In progress** or **Resolved**. Organisers answer them in **Console** > **Help**. See [Getting help](explanation/getting-help.md).

### Home

The first page after you sign in, at the top of the sidebar. It shows your next step, or the events you run.

### Hosting space

Where a team's app runs, with its own web address.

### Intake

A few questions each team member answers before the event: what they bring, their laptop, their GitHub username and anything the organisers should know. About 3 minutes. See [How to complete your intake](how-to/builder/complete-your-intake.md).

### Invite link

A single-use link from an organiser or admin (`/invite#token=…`) that sets up a new account with a password. A [reset link](#reset-link) is the kind that sets a new password. Not the same as a [team invite](#team-invite). See [Invite links and accounts](explanation/invite-links-and-accounts.md).

### Join link

A link a team leader shares so people can join the team. A kind of [team invite](#team-invite).

### Locked link

An invite link that works only for one email address. An **unlocked** link works for whoever opens it first.

### Needs attention

The list at the top of the console **Overview**: the teams and problems that need an organiser now, each with its next action. See [How to read the console overview](how-to/organiser/read-the-console-overview.md).

### Organiser

The person running an event. The app shows this role as **Organiser** (`event-manager` in the command line). An organiser can manage every event, or one event. See [Roles and permissions](reference/roles-and-permissions.md).

### Participant

Anyone signed in. On the team page, a team member who doesn't build with Claude Code.

### Pause AI

An organiser's action in the console that stops Claude for one team or one builder, without closing the access window for everyone. Organisers can resume it at any time. See [How to pause AI for a team or a builder](how-to/organiser/pause-ai-for-a-team-or-builder.md).

### People and roles

The admins' page in the sidebar, under **Admin**, that lists every account and gives or takes away the admin and **Organiser** roles. See [How to give someone a role](how-to/admin/give-someone-a-role.md).

### Provider key

An API key for an AI provider account (for example an Anthropic API key) that an admin stores in the **AI gateway** so [upstreams](#upstream) can reach Claude. It is stored encrypted and nobody can read it back. See [How to add an AI provider key](how-to/admin/add-an-ai-key.md).

### Repository

The team's code on GitHub. The team leader creates it from the team page; members with a confirmed GitHub username are invited.

### Reset link

An invite link that sets a new password on an existing account. Works once, for 24 hours. Admins make them for any account; organisers for the participants of their own events. Only the newest reset link for an account works.

### Routing

Which [upstream](#upstream) serves each AI request for an event. Organisers read it in **Console** > **AI routing**; admins change it in the **AI gateway**.

### Spend cap

The most one team may cost in US dollars. It pays for the team's hosting, database and builds first; the rest is its AI spend budget.

### Team board

The team's Miro board, on the team page, for planning and sketching together. See [How to use the team board](how-to/team-member/use-the-team-board.md).

### Team invite

An email invite or [join link](#join-link) from a team leader that puts you on their team.

### Team leader

The team member who registered the team, or was handed the role. Invites people, creates the repository and can withdraw the team.

### Team member

Anyone on a team. In the guide, often a member who doesn't build with Claude Code: they design, research, write and test.

### Team page

Everything about one team, in tabs: **Overview**, **Build**, **Ideas**, **Team**, **Help** and, for the leader, **Settings**. The order of the tabs follows your role: builders see **Build** first, team leaders **Team**. Open it from **Your teams** in the sidebar.

### Upstream

One route from the AI gateway to an AI provider account, with its own [provider key](#provider-key), limits and share of the load. The gateway spreads requests across the upstreams in its **Upstream pool**. See [How to add an AI upstream](how-to/admin/add-an-ai-upstream.md).

### Verified, vouched

How sure PathCreators is that an email address belongs to the person using it. **Verified** by an email sign-in (or by an organiser's locked link); **vouched** when someone typed it on an unlocked link. See [Invite links and accounts](explanation/invite-links-and-accounts.md#vouched-is-not-verified).

### Your next step

The card at the top of Home and the team page that shows the one thing to do now.
