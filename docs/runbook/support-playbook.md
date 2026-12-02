# Support playbook

A builder or team is stuck. Find what they are seeing below, check the console, and do what it
says. When a step says "platform team", hand over: the team name, the time, and what the
console showed (the **Last error** line, or the doctor report).

- [The help requests inbox](#the-help-requests-inbox)
- [Quick lookup: what the builder sees](#quick-lookup-what-the-builder-sees)
- [Reading a doctor report](#reading-a-doctor-report)
- Cases: [can't sign in](#cant-sign-in-to-pathcreators) ·
  [invite links](#giving-someone-an-invite-link-account-with-a-password) ·
  [Creator won't sign in](#creator-wont-sign-in-or-start) ·
  [setup failed](#a-teams-setup-failed) ·
  [repository or invitation](#repository-or-invitation-problems) ·
  [AI budget used up](#ai-budget-used-up) ·
  [database full](#database-full) ·
  [app won't deploy](#their-app-wont-deploy) ·
  [shared sign-in](#a-sign-in-looks-shared) ·
  [Miro board](#miro-board) ·
  [someone joins or leaves late](#someone-joins-or-leaves-late)

---

## The help requests inbox

Builders ask for help in three ways, and all three land in **Console** → **Help requests**:

- **Get help** on the team page (**Send to the organisers**), with an optional message;
- `creator doctor --send` in the terminal, which attaches the doctor report;
- `/help-me` inside Claude Code, which does the same.

Each new request emails the event's managers (*"A team at … asked for help"*). A person can
send 5 requests an hour; after that the team page tells them to find an organiser.

To work a request:

1. Use **Open** / **In progress** / **Resolved** / **All** to filter.
2. Read the team, who sent it, and their message. A **Doctor: …** badge means a report is
   attached (**Doctor: 1 failed**, **Doctor: 2 warning(s)** or **Doctor: all OK**). Anything that looked like a password or key was removed
   before it was stored.
3. **Show the team context and doctor report**: the team's status and size, where the event is
   in its AI access, **Hosting space**, the app, the **Repository**, and each doctor check.
   This is a snapshot from when they asked.
4. **Assigned to**: pick yourself or another manager. Assigning moves it to **In progress**.
   The member is emailed that someone is looking; the manager you pick is emailed too.
5. **Note for the member** → **Save note**: short and plain. They see it on their team page.
6. When it is fixed, **Status** → **Resolved**. The member is emailed, with your note.

Requests are deleted 30 days after the event.

---

## Quick lookup: what the builder sees

Claude Code shows these as errors starting with "PathCreators:".

| They see | Meaning | Do |
| --- | --- | --- |
| *the build window for … has not opened yet. It opens on …* | AI access hasn't opened | Nothing; it opens at that time. To open earlier, [edit the event](timeline.md#create-the-event) before it opens |
| *event closed. The build window for … has ended* | AI access closed | Expected after close. To give more time: **Keep AI access open longer** / **Reopen AI access** (read the warning in [timeline: Close](timeline.md#close) first) |
| *AI access for … was opened again after it closed … run `creator login`* | You reopened after the close-out started | They run `creator login` |
| *your AI access is paused by the event team* | You (or another manager) suspended them | **Events** → **Teams** → **Members of …** → **Restore AI** if appropriate |
| *your team's AI access is paused by the event team* | Team suspended | **Events** → **Teams** → **Restore AI** |
| *your team is not approved for this event yet* / *wasn't approved* | Team not approved | [Approve](timeline.md#approving-teams) or explain the rejection |
| *you are no longer a builder on this team* | Their **I'll build with Claude Code** tick is off, or they left | They tick it on the team page (**Your team**); then `creator login` |
| *this device is not signed in* / *your builder token is not valid or has expired* | Signed out with `creator logout`, or the sign-in expired | `creator login` |
| *an organiser signed this computer out* | You (or another manager) pressed **Sign out this computer** | `creator login` if they should still build; otherwise explain |
| *you signed in on another computer, so this one was signed out* | They signed in on a 6th laptop (the oldest is signed out) | `creator login` on the laptop they want to use |
| *team quota reached …* | Team used its AI budget, tokens, requests or reached the spend cap | [AI budget used up](#ai-budget-used-up) |
| *your team is sending AI requests too fast* / *has … AI requests running at once* | Team-wide rate limit | Wait a few seconds; normal when several builders run big tasks |
| *your team's AI budget is still being set up* | The team was approved moments ago | Wait a minute; if it lasts, platform team |
| *the model … is not available at this event* | They picked a model the event doesn't allow | They pick another with `/model` |
| *AI capacity is busy right now. Try again in … seconds* | All upstreams are failing or full | One builder: wait. Many: [gateway-outage.md](gateway-outage.md) |
| *something went wrong in the gateway* | Gateway error | If it repeats or affects many: [gateway-outage.md](gateway-outage.md) |
| *this conversation is too long …* | Context too big | They use `/clear` or `/compact` |

---

## Reading a doctor report

`creator doctor` prints one line per check: OK, a warning, a failure or skipped, with a fix.
The same lines appear in the request's **Doctor report**.

| Check | If it fails or warns |
| --- | --- |
| **Computer type** | Unsupported system. Loan laptop or pairing |
| **PathCreators sign-in** | `creator login` |
| **Claude Code** | `creator setup --install-claude-code` |
| **Claude Code settings** / **Other AI credentials** | Another AI key on the laptop is interfering. Follow the fix line; `creator setup` repairs settings |
| **FaithTech plugin and skill** / **FaithTech skill** | `creator update` |
| **AI gateway** | Their internet first. If many builders fail: [gateway-outage.md](gateway-outage.md) |
| **Design inspiration (Mobbin)** | `creator setup` reconnects it. If many builders fail, platform team |
| **Team AI quota** | [AI budget used up](#ai-budget-used-up) |
| **GitHub invitation** | They accept the invitation (GitHub email or github.com/notifications), or **Resend invite** |
| **Team repository access** / **Team repository on this computer** / **Default branch** | Accept the invitation, then `creator setup`. If GitHub asks them to sign in, they sign in to GitHub in the browser it opens |
| **Keychain** | Follow the fix line; `creator login` again |

---

## Can't sign in to PathCreators

**They say:** "I never got the code" / "the code doesn't work".

**Check:** nothing in the console; this is before they are on a team.

**Do:**
1. Check spam, and that they typed the address they were invited with.
2. Codes and links last 15 minutes and work once. Ask them to press the button again.
3. After 5 emails in an hour to the same address from the same network, PathCreators stops
   sending for a while. Wait, or use the link from the newest email.
4. Still nothing: platform team (email delivery).
5. If they signed up with a password (an invite link), they can sign in with it on the
   **Password** tab. Forgot it? An admin makes them a reset link (below).

> **Before the first real event:** rehearsed with Mailpit (go-live G-5).

## Giving someone an invite link (account with a password)

Use it when email can't reach people (staging, testers) or to hand someone a ready account.

**In the console (Console → Invite people):**
1. Choose **Participant** (or, admins only, **Event manager**), the event, how long it works
   (7 days by default) and how many links. **Inviting someone specific? Lock the link to their
   email** (event-manager links must be locked). An unlocked link is for anyone you hand it
   to: if someone types another person's address into it, that person takes the account back
   (and its password is removed) the first time they sign in with an email link.
2. Press **Make links**. Copy each one **now**: it is shown only once.
3. Send each person their own link, privately (a direct message, not a group chat). Each link
   works once: they choose a name, email and password, and are signed in.
4. Sent to the wrong place? Press **Revoke** next to it under **Open links**.

**Forgot their password (admins):** in **Invite people → Reset someone's password**, type the
address they sign in with and press **Make a reset link**. It works once, for 24 hours, and
signs them out everywhere else. Only the newest reset link works.

**From a terminal** (staging or production, needs cluster access):

```sh
kubectl -n pathcreators-system exec deploy/pathcreators-api -- \
  python -m pathcreators.domain.users invite --role participant --count 5
kubectl -n pathcreators-system exec deploy/pathcreators-api -- \
  python -m pathcreators.domain.users invite --role event-manager --email sam@example.org \
  --event <event-id>
kubectl -n pathcreators-system exec deploy/pathcreators-api -- \
  python -m pathcreators.domain.users invite --reset --email maya@example.org
```

**Granting a role to someone who set up through an invite link:** `grant` refuses until they
have signed in once with an email link or code (so we know the address is theirs). If they
can't, `grant --reclaim` removes the invite's password and signs everyone out of that account
first; they then sign in by email.

**They say "this link doesn't work any more":** it was used, revoked or expired. Make a new
one. **"There's already an account for this address":** they already have an account; they
sign in, or an admin makes a reset link. Event managers can make participant links for their
own events only; admin links can't be made at all.

## Creator won't sign in or start

**They say:** "`creator login` says I can't" / "Creator stops before Claude starts".

**Check:** the browser page `creator login` opens says why (*team not approved*, *not a
builder*, *event over*). Creator's own first lines name the failing check.

**Do:**
- Team not approved → approve it.
- Not a builder → they tick **I'll build with Claude Code** on the team page → `creator login`.
- *Claude Code missing* → `creator setup --install-claude-code`.
- Budget used up → [below](#ai-budget-used-up).
- Anything else → ask them to run `creator doctor --send`, then use the
  [doctor table](#reading-a-doctor-report).

## A team's setup failed

**Console shows:** **Setup failed** in **Console** → **Teams**; an alert *"…: setting up the
team's tools failed"* by email and chat; **Team environments** → the team shows **Needs
attention**, and the failed part (**Hosting space**, **Database**, **Web address**,
**Repository**) has a **Last error** line.

**Do:**
1. Read the **Last error**. If it names something on our side (a certificate, a permission,
   "the server refused"), it is a platform problem: send it to the platform team first.
2. Once they say it's fixed (or straight away for a temporary error), press **Retry** on the
   team. To redo one part from scratch, press **Re-provision** on that part (the team keeps
   its data).
3. Parts that show **Trying again** retry by themselves (*Next try at …*); you don't need to
   press anything.
4. **Provisioning isn't running on this server** at the top of the panel means nothing can be
   started or retried: platform team.

*In the rehearsal both teams' **Database** failed with "The teams database CA certificate is
not set up". The platform fix plus **Retry** brought both to **Ready** within 3 minutes.*

## Repository or invitation problems

**They say:** "I never got the GitHub invite" / "`creator setup` can't get the code".

**Check:** **Console** → **Teams** → the team → **Invites**; then the team page → **Repository** →
**Invitations**.

**Do:** follow [Invite chasing](timeline.md#invite-chasing). Also:

- **Repository** column **Not yet** and the team needs it: the leader presses **Create
  repository** on the team page. It takes about a minute.
- *"We couldn't finish creating your repository"* on the team page: the leader presses **Try
  again**. If it fails again: platform team.
- **Last sync failed** under **Created**, or **Repository problem**: platform team; builders
  can keep working with the copy they have.
- *"An earlier attempt left a repository behind"*: harmless; tell the platform team after the
  event.

## AI budget used up

**Console shows:** **AI budget 80%+**, then the alert at 100 %; **AI usage** shows *% of
budget*, *of spend cap*, *of tokens* or *of requests*. The builder sees *"team quota reached"*.

**Do:**
1. Tell the team: their code is safe; they can keep coding by hand, plan, or use the team page
   and Miro.
2. Look at what ran out, in **AI usage**:
   - ***of tokens*** or ***of requests***: in the console, the team's **Manage** →
     **Change AI quota**, set the new number, give a reason (**Save quota**). It's audited and
     works within seconds. The team's money still can't go past what the spend cap allows; the
     dialog says so. The default **AI tokens per team** and **AI requests per team** are locked
     once AI access has opened, so this is the way to change one team during the event.
   - ***of budget*** or ***of spend cap***: the team used its money. A team on the event's
     defaults **already has the most the spend cap allows** (the cap minus that team's fixed
     costs), and the platform team can't give it more than that. The only way to give it more
     is to raise the cap for the whole event: **Edit event** → **Spend cap per team** → **Save
     changes**. Within a minute **every** team still on the defaults gets the extra, not just
     this one. Before you do it, check **Spend**: the event can now cost up to the new cap times
     the number of teams.
3. Tell the team what you decided, in the help request note or in person.

*In the simulated pilot (30 November 2026) the event manager changed a team's request limit
this way, from the console ([retro](../pilot/retro.md), P-2).*

## Database full

**Console shows:** **Database nearly full**; in **Team environments**, **Database nearly full**
or **Database full** and **Database size**. A full database is read-only (the team can read but
not save) and, well over the limit, stopped.

**Do:**
1. **Open cleanup window** → confirm. The team can delete data for a while even over the limit.
2. Ask the team to delete what they don't need (test data, large logs).
3. **Compact** → confirm (it frees the space; it can take a few minutes).
4. **End cleanup** → confirm. If it is still over the limit, it goes back to read-only.

## Their app won't deploy

**Console shows:** **Last deploy** → **Failed** (the link opens the deploy log on GitHub);
**Last deploy failed** badge. The team page **Your app** shows **Recent deploys**.

**Do:**
1. Open the log; the last red step usually says what broke (a failing test, a typo).
2. The team fixes it and pushes again to `main`. Every push to `main` deploys.
3. If the log says it couldn't reach the cluster or registry, or the team's **Setup** isn't
   **Ready**: platform team.

> **Before the first real event:** deploys were not part of this rehearsal; they need the real
> GitHub org and Actions (go-live G-8, G-12).

## A sign-in looks shared

**Console shows:** **Alerts** → **Sign-ins that look misused**, raised when one builder's
sign-in is used from **4 or more networks within 10 minutes**, or sends 900 or more requests in
5 minutes: *Used from n networks* or a burst, **Still happening** or **Stopped**.

**Do:**
1. Talk to the builder first. Moving between home, venue and phone hotspot is normal; three or
   more at once is not.
2. **Pause AI** stops that person's Claude within a minute (restore it later from the event
   page). **Sign out this computer** stops that one sign-in within seconds; they can
   `creator login` again, and a copy someone else had stops working. Their Claude Code says
   *"an organiser signed this computer out. Run `creator login` to sign in again"* straight
   away, so they know what happened.

## Miro board

**They say:** "Someone outside the team changed our board" / "our board link got out".

**Do:** the team presses **Get a new board link** in **Brainstorming board** on its team page.
Their work stays.

## Someone joins or leaves late

- **Joining:** the leader invites them until the event starts; after that, nobody new can join.
  Their GitHub invitation goes out within a minute of confirming their username.
- **Leaving:** the leader presses **Remove** next to them (or they press **Leave team**) on
  the team page. Their repository
  access and Claude sign-ins are removed within a minute. A person you suspended stays
  suspended even on another team of the same event.
- **Taking someone off a team yourself, during the event** (for example, they joined the wrong
  team). The console has no button for this yet. Ask the platform team, or run it yourself on
  a machine with the platform's `database_url` secret, as an event manager of that event:

  ```
  just backend::sync
  cd backend && uv run python -m pathcreators.domain.teams remove-member \
      --team <team-id> --user <their email> --as <your email> --reason "<why, a sentence>"
  ```

  It prints *"Removed … their tokens are revoked"* and is audited under your name. Their
  builder sign-ins stop before it returns; their repository access and the team's deploy
  credential follow within seconds. Their Claude Code says *"you are no longer a builder on
  this team"*. **A team leader can't be removed once the event has started**: reject or
  withdraw the team instead. To stop someone without removing them, use **Pause AI**.
- **A team drops out:** the leader presses **Withdraw team**. Everyone is emailed and leaves.
