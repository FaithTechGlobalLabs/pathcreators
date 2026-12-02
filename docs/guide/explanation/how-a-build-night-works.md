# How a build night works

A FaithTech build night brings small teams together to build an app in a few hours, with Claude Code doing much of the typing. PathCreators carries each team from the first sign-up to the clean-up a month later, so that on the night everyone can build instead of setting things up.

This page explains the journey and why it's shaped this way. For the buttons, see your role's tutorial.

![Seven stages from left to right: set up, register, intake, approve, environments, the night, close-out.](../images/shared/how-a-build-night-works-1.svg)

## 1. The organiser sets up the event

An [organiser](../glossary.md#organiser) creates the [event](../glossary.md#event): its dates and time zone, when [AI access](../glossary.md#access-window) opens and closes, how many teams and people it takes, and each team's [AI budget](../glossary.md#ai-budget) and [spend cap](../glossary.md#spend-cap).

AI access is separate from the event's own times on purpose. It can open up to 7 days early, so builders can set up at home, and it can stay open a little after the end. Once it opens, the times and default budgets lock, so nobody's limits change in the middle of the night.

## 2. Teams register

A [team leader](../glossary.md#team-leader) registers the team for the event and becomes its leader. They invite the others by email or with a [join link](../glossary.md#join-link). Everyone joins with their own email address, so each person has their own sign-in and their own record.

Each member says whether they'll build with Creator, by ticking **I'll build with Creator**. [Builders](../glossary.md#builder) use Claude Code on a laptop; the others ([team members](../glossary.md#team-member)) design, research, write and test on the [team page](../glossary.md#team-page), the [team board](../glossary.md#team-board) and [design inspiration](../glossary.md#design-inspiration). Teams change until the event starts; after that the team is fixed.

## 3. Everyone fills in the intake

The [intake](../glossary.md#intake) is a few questions, about 3 minutes: what you bring, which laptop you'll use, your GitHub username, and anything the organisers should know. It does two jobs:

- It gets each builder ready. Their GitHub username is how they get into the team's repository, and their laptop tells the organisers who needs a loan laptop or a partner.
- It shows the organisers who is coming. **Console** > **Who is coming** lists who still needs a nudge.

Reminders go out by themselves 7 and 2 days before the event.

## 4. The organiser approves each team

An organiser looks at each team and approves or rejects it (the [approval](../glossary.md#approval)). A rejected team gets a reason, can fix it, and can be approved later. Approval is a person's decision because each approved team costs money and takes a place in the room. Only approved teams count towards the event's team limit.

## 5. Each approved team gets its environment

Approval starts the setup of the team's [environment](../glossary.md#environment), up to 3 days before AI access opens. Each team gets:

- a [**hosting space**](../glossary.md#hosting-space) with a web address, where the app runs;
- a **database** of its own;
- a [**repository**](../glossary.md#repository) on GitHub, which the leader creates from the team page. Each member with a confirmed GitHub username is invited to it.

Every push to the repository's `main` branch [deploys](../glossary.md#deploy) the app. The team page's checklist shows what is done and what is still to do, so the team arrives ready.

## 6. The night

When AI access opens, builders sign in to [Creator](../glossary.md#creator) on their laptop (`creator login`), get the team's code (`creator setup`), and start [Claude Code](../glossary.md#claude-code) from Creator. Claude Code works through PathCreators, so nobody needs their own AI account or key. Every request counts against the team's shared AI budget.

During the night:

- The team page shows the app, the deploys and the AI budget. Anyone can select **Get help** to reach the organisers; see [Getting help](getting-help.md).
- The organisers watch the [console](../glossary.md#console): who needs help, which teams are stuck, and how much each team has spent. They can [pause AI](../glossary.md#pause-ai) for a team or a person, raise a team's [AI quota](../glossary.md#ai-quota), close AI access early or keep it open longer.

## 7. Close-out

When AI access closes, at its time or because an organiser closed it early, Claude Code stops answering. This starts the [close-out](../glossary.md#close-out). Code already pushed is safe. Every member gets an email an hour before (and the day before, for windows longer than a day).

An hour after the close, PathCreators finishes the night by itself:

- builders are signed out of Creator;
- the repository becomes **read-only** in FaithTech's GitHub; for 30 days the leader can move it to their own GitHub account;
- the database is **copied**, and members can download the copy;
- the app stays online for demos and judging for **14 days**, then it's removed;
- after **30 days**, the database and its copy are deleted.

A database is never deleted without a working copy. If a step fails, the organisers see it in **Console** > **Close-out** and retry it.

The timings exist to keep costs and personal data small: nothing from a build night lingers on FaithTech's accounts longer than it needs to. The exact numbers are in [Limits and timings](../reference/limits-and-timings.md#hosting-and-after-the-event).

## Related

- [AI budget and access window](ai-budget-and-access-window.md)
- [Invite links and accounts](invite-links-and-accounts.md)
- [Getting help](getting-help.md)
- [Statuses and badges](../reference/statuses-and-badges.md)
