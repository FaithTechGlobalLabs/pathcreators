# Gateway or AI provider outage

Use this page when Claude stops answering for **several builders or teams at once**. One
builder with a problem is a [support case](support-playbook.md).

PathCreators sends every builder's Claude request through its AI gateway to a pool of
**upstreams** (AI provider accounts). Tier 1 serves first. When an upstream fails, the gateway
stops using it for a short while ("cooling down"), sends requests to the next tier, and tries
the failed one again by itself. Most outages of one provider are invisible to builders.

You can't fix the gateway or a provider yourself. Your job is to **spot it, tell the platform
team, keep the room calm and give the time back**. The platform team's side (Alertmanager,
dashboards, the gateway pods) is in
[docs/engineering/observability.md](../engineering/observability.md#alerts).

## How you find out

| Signal | Where | Means |
| --- | --- | --- |
| Builders see *"AI capacity is busy right now. Try again in … seconds"* | Claude Code | Every upstream for the event is failing or full |
| Builders see *"something went wrong in the gateway"* or *"the AI provider dropped the connection"* repeatedly | Claude Code | Gateway or provider errors |
| Email *"An AI provider connection is failing (<name>)"* | Inbox (admins and every-event managers only, not chat) | One upstream failed 3+ times in a row |
| An alert that AI requests are failing for your event | Email and chat | 10 % or more of at least 20 requests in 5 minutes failed |
| **Alerts** shows **All events** · **Still happening** | Console | Same as the email above |
| **AI routing** (**AI upstreams and routing**) → *Which upstream served each request*: **none available** · **capacity busy** | Console | Requests found no working upstream |
| **AI gateway** → **Upstream pool**: **Failing, cooling down** or **Recovering** | Admin screen | Which upstream, and its **Last error** |
| Several help requests about Claude in a few minutes | **Help requests** | |

**Important.** If you manage only one event (not every event), you do **not** get the
"AI provider connection is failing" email. And when *every* upstream is down, builders get
"capacity busy", which does not count as a failure for your event's own alert. So in a total
outage the first signal may be builders at the help desk. Check the console's **AI upstreams
and routing** panel as soon as two builders report it.

## What to do

1. **Confirm it is wide.** At least two teams affected, or **none available · capacity busy**
   rows in **AI upstreams and routing**. If only one builder: support playbook.
2. **Tell the platform team now.** Say: the event, the time it started, what builders see
   (copy the message), and what **Alerts** and **AI upstreams and routing** show. If an admin
   is at hand, ask them to open **AI gateway** → **Upstream pool** and read the **Last
   error** on each upstream.
3. **Tell the room.** Something like: *"Claude is having a hiccup with our AI provider. Your
   code is safe. Keep working on the parts that don't need Claude (sketch in Miro, test what
   you have, write your pitch). We'll give you the time back."*
4. **Don't** suspend teams, close AI access or ask builders to reinstall: none of these help
   and they create new problems. **Close AI access now** in particular ends the event: an hour
   later everyone is signed out and repositories go read-only. Ask builders not to run `creator logout` or `uninstall`.
5. **Watch for recovery.** The gateway tries each failed upstream again on its own. Recovery
   shows as:
   - builders' prompts work again (try one yourself if you have a builder sign-in, or ask a
     builder);
   - **AI upstreams and routing** shows new rows with **OK**;
   - **Upstream pool** shows **Healthy**;
   - the alerts change to **Cleared** (within a few minutes).
6. **Give the time back.** **Events** → your event → **AI access** → **Keep AI access open
   longer** → set **Close AI access at** to the old time plus the outage → **Reason** (e.g.
   "AI was down for 10 minutes") → **Save new closing time**. Builders keep working with the
   sign-in they have; the close reminder is re-sent for the new time. You can go up to 24 hours
   after the event's end.

   A longer window costs more hosting and builds, so it must still fit the **Spend cap per
   team**. If the dialog refuses with a message about the spend cap (*"… more than the $… spend
   cap"*), either give back less time, or first raise the cap (**Edit event** → **Spend cap per
   team**, which stays editable while AI access is open; the message names the lowest cap that
   works) and then extend again.
7. **Afterwards** note in the help requests (or your event notes) when it started, when it
   recovered and how much time you gave back.

## What the admin can do (platform side, for reference)

These are admin actions in **AI gateway**, usually on the platform team's advice:

- **Disable** an upstream that keeps failing, so the gateway stops trying it. Requests go to
  the others within seconds.
- **Add an upstream** or **Enable** a spare one (a second key, another tier). Another kind of
  provider needs a passing capability test first.
- **Rotate key** if the provider revoked or rate-limited a key; the new key is used within
  seconds, without a restart.
- Per-event routing, in the console's **AI upstreams and routing** (admins only): which
  upstreams serve this event and which models builders may use.

If the gateway itself is down (no answers at all, **Status** in the sidebar not healthy), only the
platform team can act; their on-call path is in
[observability.md](../engineering/observability.md#alerts).

## What the rehearsal showed (29 Nov 2026)

- With the tier-1 upstream failing, all 6 builder prompts were served by the tier-2 fallback;
  builders noticed nothing. **Upstream pool** showed tier 1 as **Failing, cooling down** with
  **Last error: probe: http 500**.
- With both failing, every prompt got *"AI capacity is busy right now. Try again in 30
  seconds"*. About 2 minutes later admins and the every-event manager were emailed *"An AI
  provider connection is failing"* for both upstreams, and **Alerts** showed them as **All
  events** · **Still happening**. No chat message and no event alert came (see the
  **Important** note above).
- After recovery the alerts showed **Cleared** within 2 minutes, the first prompt worked, and
  **Keep AI access open longer** moved the close by 30 minutes.

Details: [rehearsal-2026-11-29.md](rehearsal-2026-11-29.md#7-gateway-outage).
