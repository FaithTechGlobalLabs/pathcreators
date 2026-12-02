# AI budget and access window

Every team shares an AI budget, and can use it only while the event's AI access is open. This page explains what is counted, what "the closest limit" means, and what happens when the budget or the window runs out.

## Why there are limits

Builders never get an AI key of their own. [Claude Code](../glossary.md#claude-code), run by [Creator](../glossary.md#creator), reaches the AI through PathCreators, and FaithTech pays for every request. Limits keep one team from using up what was meant for everyone, keep the event inside its budget, and make sure AI stops when the event does.

## The AI budget: three measures

A team's [AI budget](../glossary.md#ai-budget) is measured three ways at once. It's shared by everyone on the team, for the whole event.

| Measure | What counts |
| --- | --- |
| **Spend** | Money, in US dollars, at the AI provider's prices. |
| **Tokens** | The text sent to and from the AI (input, output and cache writes). Cache reads don't count: Claude Code re-reads its cache on every turn. |
| **Requests** | Calls to the AI model. Refused calls, and calls the AI couldn't serve, don't count. |

The organiser sets tokens and requests per team in the event form; `0` turns AI off. Spend comes from the [**spend cap**](../glossary.md#spend-cap): the most one team may cost. The cap pays first for the team's hosting, database and builds from setup to clean-up; what is left is the team's AI spend budget.

## The closest limit

Whichever of the three a team is nearest to running out of is its [**closest limit**](../glossary.md#closest-limit). That is the one that will stop the team, so it's the one PathCreators reports.

On the team page, **AI budget** shows the percentage used of the closest limit ("62% of your AI budget used"), says which measure it is, and marks its meter **Closest limit**. The other two meters are there for completeness. The numbers update every minute.

- At **80%**, the meter says **Getting close** and the team page says **Your team is close to its AI budget.** The organisers get an alert.
- At **100%**, AI pauses for the whole team. The team page says **AI is paused for your team.** and the meter says **Limit reached**. In Claude Code, the next prompt says: "PathCreators: team quota reached. Your team has used all of its AI budget for …, so AI access is paused. Your code is safe in your repo. If you need more, ask an organiser at the help desk."

An organiser can raise one team's limits with **Change AI quota** in the [console](../glossary.md#console): its [AI quota](../glossary.md#ai-quota). See [How to open a team and change its AI quota](../how-to/organiser/open-a-team-and-change-its-ai-quota.md). After that, the team's quota no longer follows the event's defaults. A team's AI spend can never go above the spend cap minus its own fixed costs; to give more money, an admin raises the event's spend cap.

Two short-term limits also apply to a whole team: about 120 requests a minute and 12 at once. When a team hits these, Claude Code waits a few seconds and tries again by itself.

## The access window

The [access window](../glossary.md#access-window) is when builders can use Claude Code through PathCreators. It's set on the event, separately from the event's own start and end:

- It can open up to **7 days before** the event starts, so builders can install Creator and try it at home.
- It must stay open at least **1 hour**.
- When the event is set up, it closes no later than the event's end.
- On the night, an organiser can [keep it open longer](../how-to/organiser/keep-ai-access-open-longer.md), up to **24 hours after the event ends**. Builders' sign-ins are made to run out by then, which is why it can't go further.
- An organiser can also [close it early](../how-to/organiser/close-ai-access-early.md).

Before it opens, Claude Code says the build window "has not opened yet" and when it opens. Builders can still sign in to Creator before it opens. Changes reach every builder within a minute; nobody needs to do anything on their laptop.

To stop one team or one person without closing the window for everyone, organisers use [**Pause AI**](../glossary.md#pause-ai). See [How to pause AI for a team or a builder](../how-to/organiser/pause-ai-for-a-team-or-builder.md).

## What happens at the close

1. **At the closing time**, Claude Code stops answering. The next prompt says: "PathCreators: event closed. The build window for … has ended, so AI access is off. Your code is safe in your team repo." Builders can still `git push`.
2. **For one hour** (the grace period), nothing else changes. If an organiser keeps AI access open longer within this hour, builders carry on as before.
3. **After the hour**, every builder is signed out of Creator, the team's repository becomes read-only, and close-out starts. See [How a build night works](how-a-build-night-works.md#7-close-out).

If an organiser reopens AI access after that hour, builders must run `creator login` again, and close-out waits until AI access closes again.

That is why closing early is final in practice: after an hour, reopening means everyone signs in again.

## Related

- [Limits and timings: AI budget per team](../reference/limits-and-timings.md#ai-budget-per-team)
- [Statuses and badges: AI budget](../reference/statuses-and-badges.md#ai-budget)
- [How a build night works](how-a-build-night-works.md)
