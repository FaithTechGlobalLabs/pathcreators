# Event manager runbook

This runbook is for the person running a FaithTech build night with PathCreators, from the
weeks before until a month after. It assumes you have no engineer beside you. Each step says
what to open, which button to press and what you should see.

It was rehearsed end to end on the local staging stand-in on 29 November 2026. See
[rehearsal-2026-11-29.md](rehearsal-2026-11-29.md) for what happened at each step. The
simulated pilot on 30 November 2026 followed it for five injected incidents; its two runbook
gaps (P-2, P-3 in [the pilot retro](../pilot/retro.md#4-fix-list)) are fixed on these pages.

## The pages

| Page | What it is for |
| --- | --- |
| [timeline.md](timeline.md) | **Start here.** Everything to do, in order: weeks before, T-7, T-2, event day, during the event, close and after. Includes the readiness checks and invite chasing. |
| [support-playbook.md](support-playbook.md) | A builder is stuck. What they say, what to check in the console, and what to do. |
| [gateway-outage.md](gateway-outage.md) | Claude stops answering for many builders at once. |
| [close-out.md](close-out.md) | What happens to each team's repository, app and database after the event, and the close report. |

Platform setup (servers, accounts, keys, email, GitHub org) is not part of this runbook. It is
in [docs/ops/go-live.md](../ops/go-live.md). When this runbook says "ask the platform team",
it means whoever holds that list.

## Who does what

| Role | Who | What they can do |
| --- | --- | --- |
| **Event manager** (you) | Given by a FaithTech admin, for one event or for every event | Create and edit events (every-event managers only), approve teams, watch the console, answer help requests, pause AI for a person or team, close or extend AI access, follow the close report |
| **FaithTech admin** | The platform owner | Everything a manager can do, plus **AI gateway** settings: keys, upstreams, prices, capacity, per-event routing |
| **Platform team (on-call)** | Engineers | Servers, the gateway itself, on-call alerts. Their side is in [docs/engineering/observability.md](../engineering/observability.md#alerts) |
| **Team leader** | A participant | Registers the team, invites people, creates the repository, can move the repository to their own GitHub after the event |
| **Builder** | A team member who ticked "I'll build with Claude Code" | Installs Creator, uses Claude Code through PathCreators |
| **Participant** | A team member who doesn't build | Uses the team page, Miro and design inspiration |

**Getting the manager role.** An admin runs one command for you (see
[timeline.md](timeline.md#6-weeks-before-get-access)). Only managers of *every* event can
create events. A manager of one event can run it but not create it.

## Where things are in PathCreators

The sidebar on the left has **Status**, **Your teams**, **Events**, **Console** and, for
admins, **AI gateway**.

- **Events** → your event: dates, budgets, **Spend per team**, **AI access** (close now /
  keep open longer), **Teams** (approve, reject, **Pause AI…**), **Capacity**. Press
  **Edit event** to change it.
- **Console**: the event day, in sections listed under **Console** in the sidebar (one
  section at a time, each with its own page):
  - **Overview**: what needs you (**Needs attention**) and what changed lately.
  - **Teams**: every team in one table, with a **Needs attention** filter. Press a team to
    open its drawer and act on it (**Pause AI**, **Change AI quota**, **Resend invite**…).
  - **Help** (**Help requests**), **Alerts** (and **Chat alerts**), **Who is coming**
    (intakes, laptops, GitHub usernames, **Who needs a nudge**), **Environments**
    (**Team environments**), **Spend**, **Audit log**, **AI routing** (**AI upstreams and
    routing**) and **Close-out**.
  - **Invite people**: links that let someone set up an account with a password, shown
    once ([how](support-playbook.md#giving-someone-an-invite-link-account-with-a-password)).
  - If you manage more than one event, pick it in **Event** at the top right.
- **A team's page**: press a team name in the console. You see what the team sees, plus
  **Resend invite** for any member's GitHub invitation.

## Facts and decisions you need

**Spend cap (per team).** Every team has a hard cap in US dollars. It pays first for the
team's fixed costs from set-up to teardown (hosting, database, builds), and what is left is the
team's AI budget. For a 3-hour build night the fixed costs were about **$8.94** a team on
today's estimated prices, so the lowest cap the form accepts was **$10** (it needs at least
$1 of AI budget). The form tells you the lowest cap that works. Prices are estimates until
a FaithTech admin confirms them (**Estimate** badge). You can raise the cap after AI access
opens only if you are a FaithTech admin; an event manager can still lower it. Nobody can
change the times or default budgets then.

**Budgets per team.** AI tokens, AI requests and design searches, for the whole event. `0`
turns that service off. Budgets are shared by the whole team.

**Capacity.** The event page checks whether all teams at full budget fit what our AI and
design accounts can serve. **We couldn't check capacity for everything** means a FaithTech
admin hasn't entered the upstream limits (AI gateway → **Capacity** → **Edit limits**). It never blocks a save.

**Alerts.** PathCreators emails the event's managers, and posts to the event's chat channel
if you set one, when: a team's setup fails, a team's repository has a problem, a team reaches
80 % or 100 % of its AI budget, AI requests start failing (10 % or more of at least 20 in 5
minutes), or a builder's sign-in looks shared (used from 4 or more networks within 10
minutes, or an unusual burst of requests). Problems with an AI provider connection
("An AI provider connection is failing") go by **email only**, to admins and to managers of
every event. The same alert is not repeated within 30 minutes, and an event gets at most 20
alert messages an hour. Alerts show in the console's **Alerts** panel with **Still
happening** or **Cleared**.

**AI upstreams.** Builders never get an AI key. Their requests go through the PathCreators
AI gateway to a pool of upstreams set by an admin. Tier 1 serves first; higher tiers take over
when it fails, by themselves, within seconds. You can see which upstream served each request
in the console (**AI upstreams and routing**); only admins change routing.

**Design inspiration.** Builders ask for real app screens from Mobbin inside Claude Code
(`/inspire <topic>`); team members can also search on the team page (**Design inspiration** →
**What are you designing?**). Both count against the team's **Design searches per team**
(*"… of … design searches left for your team"*; **Design quota reached** when used up). The
team-page search is switched off on staging and production until Mobbin confirms the licence;
the team page then says **Not set up yet**.

**Creator.** Builders install Creator (a terminal app that runs Claude Code) from their team
page (**Build** tab → **Creator on your laptop**), sign in with `creator login` (approved in the
browser) and get their code with `creator setup`. `creator doctor` checks everything and
`creator doctor --send` (or `/help-me` inside Claude Code) sends you a help request with the
report attached.

**Console actions available to managers today.** Approve or reject teams; pause and restore
AI for a team or a person; change one team's AI quota (**Manage** → **Change AI quota**);
close AI access now or keep it open longer; retry or re-provision a team's setup; open a
database cleanup window; resend a GitHub invitation; assign and resolve help requests; sign
out a misused computer; cancel a repository move; retry a failed close step; export the close
report.

**Close AI access now is final.** An hour after AI access closes (at its time or because you
pressed it) every builder is signed out, repositories go read-only and the close-out timers
start. Reopening means every builder runs `creator login` again. To stop one person or team,
use **Pause AI**.

**Not in the console yet.** Taking someone off a team during the event is a command, not a
button (see [support playbook: Someone joins or leaves late](support-playbook.md#someone-joins-or-leaves-late)).
A team's money can only be raised by raising the spend cap for the whole event (see
[support playbook: AI budget used up](support-playbook.md#ai-budget-used-up)). Intake reminders
go out by themselves 7 and 2 days before the event; there is no way to send an extra one.

**Rules for the whole event.** Keep **Approve teams automatically** off, take people off a team
only with the command above (never a team leader once the event has started), and let no one
deploy database migration `084cb9b140ee` while AI access is open. Why:
[timeline: Rules for the whole event](timeline.md#rules-for-the-whole-event).

## Before the first real event

The rehearsal used stand-ins for these. Before the first real event, ask the FaithTech admin or
platform team to confirm each one is done. The go-live row is the reference for engineers in
[docs/ops/go-live.md](../ops/go-live.md).

| Ask them to confirm | Why it matters to you | Go-live row |
| --- | --- | --- |
| Emails go out from the real email service | Sign-in codes, invites, reminders and alerts reach real inboxes (and not spam). Rehearsed with a test inbox only. | G-5 |
| FaithTech's GitHub organisation for team repositories is set up | Repositories, invitations, and archive and transfer after the event. Rehearsed with a fake GitHub. | G-8, G-8b, G-8c, G-32 |
| Real Claude accounts are connected, with their limits entered | Claude answers builders; your event page shows **Capacity looks fine** instead of "not checked". | G-23, G-25, G-27 |
| The Mobbin account is live, and Mobbin has agreed to the team-page search | `/inspire` and the team page's **Design inspiration** show real screens. Until Mobbin agrees, the team page says **Not set up yet**. | G-20 |
| The Miro app is installed | Each team gets its board. | G-21 |
| Team databases can be set up | Without this, every team's setup fails at **Database** (it happened in the rehearsal). | G-11, G-11b |
| Alerts can be posted to a chat channel | **Chat alerts** accepts only a public `https://` address in production. | G-30 |
| Alerts reach on-call (email or Slack receiver) | A long AI provider outage pages the platform team, not only you. Not seen in the pilot (P-7). | G-10 |
| Creator is built and signed for this server | Builders' installers and `creator login` point at the right PathCreators address. | G-26, G-29, G-31 |
| The screen-reader (VoiceOver) pass is done | Participants who use VoiceOver can sign in and fill the intake. | G-42 |
| The privacy notice gives the keep periods | Participants must be told apps are kept 14 days and databases and repositories 30 days (or whatever FaithTech decides). | G-32 |
