# Glossary

The words PathCreators uses, in alphabetical order.

### Access window

The time when builders can use Claude Code through PathCreators, from **AI access opens** to **AI access closes**. Set on the event, separately from its start and end. See [AI budget and access window](explanation/ai-budget-and-access-window.md#the-access-window).

### Admin

A **FaithTech admin**: runs the platform. Can do everything an event organiser can, for every event, plus the **AI gateway** and **System status**. See [Roles and permissions](reference/roles-and-permissions.md).

### AI budget

What a team may use of the AI for the whole event, shared by everyone on the team. Measured as spend, tokens and requests; the one nearest to running out is the **closest limit**. AI pauses for the team at 100%. See [AI budget and access window](explanation/ai-budget-and-access-window.md).

### AI gateway

The part of PathCreators that passes Claude Code's requests to the AI providers, counts them against each team's AI budget and stops them outside the access window. Also the admins' page for its upstreams, keys, prices and capacity.

### Approval

An event organiser's decision to accept a team for an event (**Approved**) or not (**Not approved**). Approval starts the team's environment.

### Builder

A team member who builds with Claude Code. Builders tick **I'll build with Claude Code** on the team page, install Creator and use the team's AI budget.

### Close-out

What happens after AI access closes: builders are signed out, the repository becomes read-only, the database is copied, and later the app and database are removed. See [How a build night works](explanation/how-a-build-night-works.md#7-close-out).

### Closest limit

Of a team's three AI measures (spend, tokens, requests), the one it will run out of first.

### Console

The event organisers' workspace for one event: **Overview**, **Teams**, **Help**, **Alerts**, **Who is coming**, **Environments**, **Spend**, **Invite people**, **Audit log**, **AI routing** and **Close-out**.

### Creator

The terminal app builders install on their laptop. It signs them in (`creator login`), gets the team's code (`creator setup`), runs Claude Code through PathCreators, and checks the laptop (`creator doctor`).

### Deploy

Putting a new version of the team's app online. Every push to the `main` branch of the team's repository deploys it.

### Design inspiration

Real app screens to look at for ideas, searched on the team page or from Claude Code. Each team has a number of design searches for the event.

### Doctor report

The laptop check results that `creator doctor --send` attaches to a help request.

### Environment

A team's **hosting space**, **database** and **repository**, set up after the team is approved.

### Event

A build night or hackathon in PathCreators, with its dates, access window, team limits and budgets.

### Event organiser

The person running an event. The app calls this role **Event manager**. Can be an organiser of every event, or of one event.

### Get help

The button on the team page that sends a **help request** to the event's organisers.

### Help request

A team's request for help, with its status: **Open**, **In progress** or **Resolved**. See [Getting help](explanation/getting-help.md).

### Home

The first page after you sign in. It shows your next step, or the events you run.

### Hosting space

Where a team's app runs, with its own web address.

### Intake

A few questions each team member answers before the event: what they bring, their laptop, their GitHub username and anything the organisers should know. About 3 minutes.

### Invite link

A single-use link from an organiser or admin (`/invite#token=…`) that sets up a new account with a password. A **reset link** is the kind that sets a new password. Not the same as a **team invite**. See [Invite links and accounts](explanation/invite-links-and-accounts.md).

### Join link

A link a team leader shares so people can join the team. A kind of **team invite**.

### Locked link

An invite link that works only for one email address. An **unlocked** link works for whoever opens it first.

### Participant

Anyone signed in. On the team page, a team member who doesn't build with Claude Code.

### Repository

The team's code on GitHub. The team leader creates it from the team page; members with a confirmed GitHub username are invited.

### Reset link

An invite link that sets a new password on an existing account. Works once, for 24 hours. Only admins make them.

### Spend cap

The most one team may cost in US dollars. It pays for the team's hosting, database and builds first; the rest is its AI spend budget.

### Suspend AI

An organiser's button on the event page that pauses AI for one team or one builder, without closing the access window for everyone. The console calls it **Pause AI**.

### Team invite

An email invite or join link from a team leader that puts you on their team.

### Team leader

The team member who registered the team, or was handed the role. Invites people, creates the repository and can withdraw the team.

### Team member

Anyone on a team. In the guide, often a member who doesn't build with Claude Code: they design, research, write and test.

### Team page

Everything about one team, in tabs: **Overview**, **Team**, **Build**, **Ideas**, **Help** and, for the leader, **Settings**.

### Verified, vouched

How sure PathCreators is that an email address belongs to the person using it. **Verified** by an email sign-in (or by an organiser's locked link); **vouched** when someone typed it on an unlocked link. See [Invite links and accounts](explanation/invite-links-and-accounts.md#vouched-is-not-verified).

### Your next step

The card at the top of Home and the team page that shows the one thing to do now.
