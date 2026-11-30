# Running an event: the timeline

Work down this page. Each section has a checklist and the details below it. Screen names and
buttons are in **bold**, exactly as PathCreators shows them. "The console" means
**Console** in the top bar.

| When | What | Section |
| --- | --- | --- |
| 6+ weeks before | Get access, check the platform is ready, create the event, set chat alerts, open registration | [Weeks before](#weeks-before) |
| From registration | Approve teams | [Approving teams](#approving-teams) |
| T-7 days | Readiness checks, first chase | [T-7](#t-7-readiness-checks) |
| From the first repository | Chase GitHub invitations | [Invite chasing](#invite-chasing) |
| T-2 days | Final checks, second chase | [T-2](#t-2-final-checks) |
| Event day | Before doors, opening | [Event day](#event-day) |
| During | The monitoring loop | [During the event](#during-the-event) |
| End | Close AI access | [Close](#close) |
| After | Close report, 14 and 30 days | [After the event](#after-the-event) and [close-out.md](close-out.md) |

---

## Weeks before

- [ ] You have the event-manager role and can sign in
- [ ] The platform is ready (ask a FaithTech admin)
- [ ] The event is created and the capacity and spend notices are understood
- [ ] Chat alerts are set and the test message arrived
- [ ] Team leaders have the registration link

### 6 weeks before: get access

1. Ask a FaithTech admin to give you the event-manager role. They run, where PathCreators
   runs:
   `python -m pathcreators.domain.users grant --email <your email> --role event-manager`
   (add `--event <event id>` to limit you to one event). You need the every-event role to
   *create* an event.
2. Open PathCreators and sign in with that email address. PathCreators emails you a code
   ("*123456* is your PathCreators sign-in code"). Type it in, or open the link in the email.
3. You now see **Events** and **Console** in the top bar, and an **Event manager** badge next
   to your name.

> **Before the first real event:** sign-in emails come from the real email provider
> (go-live G-5). Ask the platform team to confirm one arrives, and that it isn't in spam.

### Check the platform is ready

Ask a FaithTech admin to confirm, and look yourself where you can:

- **Status** (top bar): **API: healthy · DB: connected**.
- **AI gateway** (admin only) → **Upstream pool**: at least one upstream, enabled, showing
  **Healthy** or **No traffic yet**, not **Failing, cooling down**.
- **AI gateway** → **Capacity**: the upstream limits are filled in. If they aren't, your event
  page will say **We couldn't check capacity for everything**.
- The go-live list ([docs/ops/go-live.md](../ops/go-live.md)) has no open item that your event
  needs. See [README: Before the first real event](README.md#before-the-first-real-event).

### Create the event

**Events** → **Create an event**. Fill in:

| Field | What to put | Notes |
| --- | --- | --- |
| **Event name** | What participants will see | You can change it later |
| **Time zone** | Where the event happens | Every time on the form is in this zone |
| **Starts**, **Building starts**, **Ends** | The event itself | **Ends** never moves, even if you extend AI access |
| **AI access opens** | When builders can start using Claude | Up to 7 days before the event, so builders can set up at home. Must be in the future. |
| **AI access closes** | When Claude stops | At least an hour after it opens. You can close early or extend on the day. |
| **Most teams**, **Most people per team** | Your room's limits | You can change them later |
| **AI tokens per team**, **AI requests per team**, **Design searches per team** | For the whole event, shared by the team | `0` turns that service off |
| **Spend cap per team (US dollars)** | The most one team may cost | See below |
| **Approve teams automatically** | **Leave off** and approve each team yourself | Required ([event day rules](#rules-for-the-whole-event)). You can reject a team either way |
| **Miro boards** | **A board for each team (recommended)** | One shared board is an admin-only fallback |

Press **Create event**. Then read the event page:

- **Spend cap.** If the cap is too low you get **Not quite ready: 1 field needs attention** and
  a message such as *"Each team's fixed costs come to about $8.94 from set-up to teardown
  (hosting $4.57, database $3.41, CI $0.96), which is more than the $5 spend cap. Raise the
  cap to at least $10, or make AI access shorter."* Raise it and save again. **Spend per team**
  then shows the fixed costs and what is left for AI.
- **Capacity.** **Capacity looks fine** is what you want. **This event may need more than our
  AI and design accounts can serve** means: lower the team limit or budgets, or ask an admin to
  add capacity. **We couldn't check capacity for everything** means an admin hasn't entered
  the upstream limits; ask them.
- Once AI access opens, the times, time zone and default budgets are locked
  (**Some of this event's setup is locked**). Name, team limits, spend cap and approval stay
  editable through **Edit event**.

### Set chat alerts (optional, recommended)

Alerts always go to the event's managers by email. To also post them to a team chat channel:

1. In Slack (or Mattermost, Rocket.Chat, Teams workflows), create an incoming webhook for
   your organisers' channel and copy its address.
2. **Console** → **Alerts** → **Chat alerts** → paste it in **Webhook address** → **Save
   webhook**.
3. Press **Send a test message**. The channel gets *"This is a test. Alerts for this event will
   appear here."* If not, check the address and save it again.

The webhook address is a **secret**: anyone who has it can post into your channel. Paste it only
into PathCreators; don't put it in emails, chat messages or shared documents. It can't be shown
again once saved. Use **Replace the webhook address** or **Remove webhook** to change it, and
create a new one in Slack if it leaked.

> **Before the first real event:** in production only public `https://` addresses are
> accepted (go-live G-30).

### Open registration

Team leaders register their team themselves. Send them:

- the PathCreators address, and
- the registration link: the PathCreators address followed by `/teams/register/<event id>`.
  The event id is the last part of your event page's address (`/events/<event id>`).
  Leaders can also find it themselves: **Your teams** → **Register a team**.

Tell everyone, in your invitation email:

- Each person signs in with **their own email address**. A leader invites people from the
  team page (**Invite people** → **Invite by email**, or **Share a join link**).
- Every member fills in the **intake** (about 3 minutes). Builders must give their **GitHub
  username**: their repository invitation depends on it.
- Builders need a laptop with **macOS 13 or newer**, **Windows 10 or 11**, or **Ubuntu 22.04
  or newer**. Chromebooks and tablets can't run Creator.
- People join a team as participants. Anyone who will build ticks **I'll build with Claude
  Code** on the team page (**Your team**). Without the tick they can't sign in with Creator.
- Registration and team invitations close when the event starts.

---

## Approving teams

Do this as teams register, and at least daily from two weeks before.

1. **Events** → your event → **Teams**. Each team shows **Waiting for approval** until you
   decide. Open **Members of …** to see who is on it.
2. **Approve** → optional **Note for the team leader** → **Approve team**. The leader gets an
   email (*"Your team for … is approved"*).
3. **Reject** → **Reason** (required: say what is wrong and what would fix it) → **Reject
   team**. The leader is emailed your reason. The team stays registered; you can **Approve**
   it later.

What approval starts, by itself:

- Each approved team gets a **hosting space**, a **database** and a **web address**, then the
  leader can create the team's **repository**. Watch **Console** → **Team environments**.
- Setup starts up to 3 days before AI access opens. Before that the team shows
  **Approved, not started yet** and **Scheduled for …**. Press **Start provisioning** to start
  it now (it then counts towards the team's hosting costs for longer).

---

## T-7: readiness checks

- [ ] Every team that should be approved is approved
- [ ] **Teams at a glance**: no **Setup failed**
- [ ] **Who is coming**: everyone who needs a nudge has been nudged
- [ ] Laptop problems have a plan (loan laptop or pairing)
- [ ] Leaders whose setup is **Ready** have created their repository

### Teams at a glance

**Console** → **Teams at a glance**. The sentence at the top says how many teams need
attention and when AI access opens. Tick **Only teams that need attention**. The
**Readiness and usage** table has one row per team:

| Column | Good | Act when |
| --- | --- | --- |
| **Needs attention** | **On track** | Any badge: see the table below |
| **Intake** | *n of n done* | Not everyone is done: see Who is coming |
| **GitHub usernames** | **All set** | *n missing* / *n not confirmed* |
| **Setup** | **Ready** (*4 of 4 parts done*) | **Setup failed**, or *Stuck: …* |
| **Repository** | **Created** | **Not yet** close to the event: nudge the leader |
| **Invites** | *n of n accepted* | *n waiting*, *over 24 h*, *n failed*: see [Invite chasing](#invite-chasing) |
| **Builders signed in** | *n of n with Creator* | Fewer, close to the event |
| **AI usage**, **Spend** | Low before the event | **AI budget 80%+** during it |
| **Help requests** | **None open** | *n open* |

| Badge | What to do |
| --- | --- |
| **Waiting for approval** | Approve or reject it (above) |
| **Setup failed** | [Support playbook: setup failed](support-playbook.md#a-teams-setup-failed) |
| **Repository problem** | [Support playbook: repository](support-playbook.md#repository-or-invitation-problems) |
| **GitHub username missing** | Nudge that member to finish the intake |
| **Invite failed** / **Invite waiting over 24 h** | [Invite chasing](#invite-chasing) |
| **No repository** | Ask the leader to press **Create repository** on the team page |
| **Builder not signed in** | Remind builders to install Creator and run `creator login` |
| **Not deployed yet** / **Last deploy failed** | Normal before the event. On the night: [support playbook](support-playbook.md#their-app-wont-deploy) |
| **AI budget 80%+** | [Support playbook: budget](support-playbook.md#ai-budget-used-up) |
| **Database nearly full** | [Support playbook: database](support-playbook.md#database-full) |
| **Asked for help** | **Help requests** panel |

Press a team's name to open its team page, as the team sees it.

### Who is coming

**Console** → **Who is coming**: totals (**Teams**, **People**, **Intakes done**, **No GitHub
username**, **Need a nudge**), then **Who needs a nudge**, a table per team, and the mix of
**Experience**, **Laptops**, **Laptop support** and **What they'd like to do**.

**Who needs a nudge** lists people by name with what they still need:

- intake not finished (and which questions);
- no GitHub username, or one GitHub couldn't confirm;
- **Laptop not supported** or not sure.

PathCreators emails everyone who hasn't finished **7 days** and **2 days** before the event
(the sentence under **Who is coming** says when the next one goes out). These two are the only
reminders: nobody gets the same one twice, and there is no way to send an extra or earlier one.
(If the server was down when one was due, it goes out as soon as it is back.) Anything more is
up to you: message people yourself, or through their leader if you don't have their address.

For laptops: plan loan laptops or pair them with a teammate. A person without a laptop can
stay on the team as a participant (untick **I'll build with Claude Code**).

---

## Invite chasing

There are two kinds of invitation. Chase both.

**1. Joining a team (PathCreators invites).** The leader's job: team page → **Invite people**
→ **Waiting to join** shows open invites and when each expires. Leaders can **Cancel invite**
and send a new one, or **Share a join link**. Invites stop working when the event starts
(*"The event has started, so you can't invite anyone new."*).

**2. The team's GitHub repository (GitHub invitations).** When the leader presses **Create
repository**, every member with a confirmed GitHub username is invited by GitHub (GitHub sends
the email). Members added later are invited within a minute of confirming their username.
Builders need to accept before they can get the code.

How to chase GitHub invitations:

1. **Console** → **Teams at a glance** → **Invites** column: *2 of 3 accepted · 1 waiting*.
   After 24 hours a waiting invite also raises **Invite waiting over 24 h**.
2. Press the team's name → **Repository** → **Invitations**. Each person shows one of:

   | Status | Meaning | What to do |
   | --- | --- | --- |
   | **Joined** | Accepted | Nothing |
   | **Invitation sent** | GitHub emailed them | Ask them to accept it: in that email, or at github.com/notifications |
   | **Invitation expired** | GitHub invitations last 7 days | **Resend invite** |
   | **No GitHub username yet** / **Username not confirmed** | They haven't given (or confirmed) it in the intake | Ask them to finish the intake: the invite follows within a minute |
   | **Not invited yet** | About to go | Wait a minute |
   | **Couldn't invite** / **Removed on GitHub** / **GitHub account gone** | GitHub refused, or the account changed | Ask them to check the username in their intake; then **Resend invite**. If it repeats, platform team |

3. **Resend invite** withdraws the old invitation and sends a fresh one. At most 3 a day per
   person. Leaders and members can also resend (members only their own; `creator doctor`
   shows it too).

> **Before the first real event:** invitations come from the real GitHub org (go-live G-8).
> Rehearsed only with a fake GitHub.

---

## T-2: final checks

- [ ] Everything from T-7 again; the 2-day intake reminder has gone out
- [ ] Every approved team: **Setup** is **Ready**, **Repository** is **Created**
- [ ] Every builder has accepted their GitHub invitation (**Invites** *n of n accepted*)
- [ ] Builders have installed Creator (**Builders signed in**). If AI access is already open,
      they can try Claude at home; if not, Creator says when it opens
- [ ] **Alerts**: nothing **Still happening**. Send a chat test message again
- [ ] Your event page still says **Capacity looks fine**
- [ ] Help-desk plan: who watches the console, who walks the room, where the loan laptops are
- [ ] Print or open [support-playbook.md](support-playbook.md) and [gateway-outage.md](gateway-outage.md)

---

## Event day

### Rules for the whole event

These come from the pre-pilot security review's
[pilot runbook gate](../security/pre-pilot-review.md#pilot-runbook-gate). The review's
decisions only hold if you keep them.

- **Keep auto-approve off.** **Approve teams automatically** stays off from creating the event
  to the close. Only approved teams count toward **Most teams**, and you approve each one. If
  someone turns it on, it is in the audit log; turn it off again.
- **Taking someone off a team during the event** has no console button yet. Use the
  `remove-member` command in
  [support playbook: Someone joins or leaves late](support-playbook.md#someone-joins-or-leaves-late).
  **A team leader can't be removed once the event has started**: reject or withdraw the team
  instead. To stop someone without removing them, use **Suspend AI**.
- **No database migration `084cb9b140ee` during an event.** Tell the platform team not to
  deploy it between AI access opening and closing: its backfill locks the usage records while
  it copies them, and every builder's Claude waits. Deploy it before AI access opens or after
  the close. A server already past it has nothing left to run: `/api/health` shows
  `schema_revision`, and staging already reports `084cb9b140ee`.

### Before doors

1. **Console**, with **Only teams that need attention** ticked. Fix what you can (approvals,
   setup **Retry**, invitations).
2. **System health**: **API: healthy · DB: connected**.
3. **Alerts**: nothing **Still happening**.
4. Ask an admin to glance at **AI gateway** → **Upstream pool**: everything **Healthy** (or
   **No traffic yet**).
5. Keep the console open at the help desk. It refreshes when you reload it.

### When AI access opens

The event status changes from **Upcoming** to **AI access open**. Until then builders who try
Claude see *"the build window for … has not opened yet. It opens on …"*. Builders start with:

```
creator login     # once per laptop; approve in the browser
creator setup     # gets the team's code onto the laptop
creator           # starts Claude Code
```

**Builders signed in** in the console counts them.

---

## During the event

Every 15 to 30 minutes, and whenever an alert arrives:

1. **Alerts**: anything **Still happening**? Each alert says what happened and what to do.
2. **Help requests**: work through **Open** ([support playbook](support-playbook.md#the-help-requests-inbox)).
3. **Teams at a glance** with **Only teams that need attention**: look for **AI budget 80%+**,
   **Last deploy failed**, **Database nearly full**, **Asked for help**.
4. **Spend**: AI so far against each team's budget.

Things you can do on the spot:

| Situation | Where | Button |
| --- | --- | --- |
| A person or team must stop using Claude (shared sign-in, misuse) | **Events** → event → **Teams** → **Suspend AI** (team) or **Members of …** → **Suspend AI** (person) | **Suspend AI access**, then **Restore AI** / **Restore AI access** later |
| A sign-in looks shared (**Sign-ins that look misused** in **Alerts**) | **Alerts** | **Pause AI** or **Sign out this computer** |
| Everyone needs more time | **Events** → event → **AI access** | **Keep AI access open longer** → **Close AI access at** → **Save new closing time** |
| AI must stop for everyone now | **Events** → event → **AI access** | **Close AI access now** → **Close AI access** (read the warning below first) |
| Claude fails for many builders | [gateway-outage.md](gateway-outage.md) | |

> **Warning: Close AI access now ends the event.** It is not a pause. One hour later every
> builder is signed out, every repository becomes read-only and the close-out timers start
> (apps removed after 14 days, databases after 30). Reopening afterwards makes every builder
> run `creator login` again. To stop one person or team, use **Suspend AI** instead; during an
> outage, don't close at all.

Changes reach every builder within a minute. Nobody needs to do anything on their laptop.
You can keep AI access open until 24 hours after the event's end at the latest.

---

## Close

- [ ] Remind teams 15 minutes before: commit and push (`git push`), and export anything from
      Miro they want to keep
- [ ] At the closing time AI access stops by itself. Press **Close AI access now** only if you
      really mean to end the event early (see the warning below)
- [ ] Builders see *"event closed … Your code is safe in your team repo"*
- [ ] Check the **Close report** the next morning ([close-out.md](close-out.md))

PathCreators emails every member of every approved team **an hour before** AI access closes,
and also **the day before** when AI access lasts more than a day. The email says when access
ends and how to keep their work. Closing early sends nothing extra.

> **Warning: closing is final after an hour.** Whether AI access closes at its time or you
> press **Close AI access now**, an hour later (the grace period) every builder is signed out,
> every repository becomes read-only, every database is copied and the close-out timers start
> (apps removed after 14 days, databases and copies deleted after 30). See
> [close-out.md](close-out.md).

If you need to reopen after closing: **Keep AI access open longer** shows as **Reopen AI
access**. Within the hour, builders carry on as before. After the hour, **every builder must
run `creator login` again**, and the close-out pauses until AI access closes again (then it
starts over with new dates).

---

## After the event

| When | What happens | Your job |
| --- | --- | --- |
| Next day | Repositories are read-only; every database has a copy | Check the **Close report** shows **No failures**; **Retry** anything failed |
| Up to 30 days | A leader can move the repository to their own GitHub account (each move waits 24 h; any member or you can cancel) | Watch for **Moving to the leader**; cancel any move a team disputes |
| 14 days after the event | Each team's app is removed | Nothing; check the report |
| 30 days after the event | Databases and their copies are deleted; the move offer ends; help requests are deleted | Export the close report as CSV for your records |

Periods count from the event's end (or from AI access closing, if that is later). Details:
[close-out.md](close-out.md).
