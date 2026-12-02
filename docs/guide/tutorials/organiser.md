# Run your first build night

In this tutorial you run a build night from start to finish as its [organiser](../glossary.md#organiser): you create the event, invite people, approve teams, watch the night from the [console](../glossary.md#console), give AI more time, and close the event cleanly.

The screenshots follow one practice event, **Guide Organiser Night**, and a live one, **Beirut Build Night**. Your event will have its own names and numbers.

**You need:**

- A PathCreators account with the **Organiser** role for every event. If you manage one event only, an admin creates the event for you: start at [part 3](#3-invite-people).
- About 30 minutes for parts 1 to 4, a week or more before the night.
- A phone, if you want to approve teams and answer help requests away from your desk.

If you haven't signed in before, see [Sign in](../getting-started/sign-in.md) and [Find your way around](../getting-started/find-your-way-around.md).

## 1. Create the event

1. In the sidebar, select **Events**, then select **New event**.
2. Under **Basics**, enter the **Event name**, for example "Guide Organiser Night", and pick the **Time zone** where the event happens.
3. Under **Schedule**, set **Starts**. PathCreators fills in the other times for a typical build night: building starts 30 minutes in and the event lasts 6 hours.

![The Schedule section with Starts filled in and How it reads listing every time in order.](../images/organiser/create-an-event-2.png)

Check **How it reads**: it lists every time in the order it happens, so a wrong date stands out.

## 2. Set the AI access window and the budget

[AI access](../glossary.md#access-window) is when [builders](../glossary.md#builder) can use [Claude](../glossary.md#claude). It can open up to 7 days before the event, so builders can set up their laptops, and it must close by the time the event ends.

1. Under **AI access**, set **AI access opens** and **AI access closes**.
2. Under **Teams**, set **Most teams** and **Most people per team**. Leave **Approve teams automatically** off: you will approve each team yourself.
3. Under **Budgets per team**, keep the defaults for your first event, and set the **Spend cap per team** you agreed with FaithTech.
4. Select **Create event**.

The event page opens with **Event created**. Its **Teams** tab is where teams wait for you; the **Schedule** and **Budget** tabs show what you set.

If the form says the spend cap is too low, raise it to the amount it gives. The cap pays for each team's hosting, database and builds first; the rest is the team's [AI budget](../glossary.md#ai-budget). [Why](../explanation/ai-budget-and-access-window.md).

## 3. Invite people

Team leaders need an account to register their team. If someone doesn't have one, make them an [invite link](../glossary.md#invite-link).

1. In the sidebar, select **Console** > **Invite people**. Check that your event is shown in the event menu at the top right.
2. Under **Who is it for?**, keep **Someone specific (recommended)** and enter **Their email address**.
3. Select **Make the link**.

   ![The Make invite links form with an email address entered and the Make the link button.](../images/organiser/make-invite-links-1.png)

4. Select **Copy link** and send the link to them in a private message.

Each link works once and is shown only once. Once they have an account, team leaders register their team for your event themselves.

To add another organiser, ask an admin: only admins can make **Organiser** links. See [How to invite an organiser](../how-to/admin/invite-an-organiser.md).

## 4. Approve teams

As team leaders register, their teams wait for your [approval](../glossary.md#approval). You get no email for each one: the number next to **Console** in the sidebar counts teams to approve plus open help requests, so check it every day or two.

1. In the sidebar, select **Events**, then select your event.
2. Under **Waiting for approval**, select **Approve** next to a team.
3. Select **Approve team**.

For a team that can't take part as it is, select **Reject** instead and say what would fix it.

![The event page with one team waiting for approval and two approved teams below it.](../images/organiser/organiser-1.png)

On your phone, the same page shows each waiting team as a card with **Approve** and **Reject**:

![The event page on a phone, with Approve and Reject under a waiting team.](../images/organiser/approve-or-reject-teams-4.png)

Once approved, a team gets its own [environment](../glossary.md#environment), and its builders can use [Claude](../glossary.md#claude) through [Creator](../glossary.md#creator) when AI access opens.

## 5. Run the night from the console

On the night, keep the console open at the help desk. In the sidebar, select **Console**.

### The overview

The overview shows how long AI access has left, five cards (**Teams**, **To approve**, **Open help**, **AI spend**, **Alerts**), the teams that need you and what changed lately.

![The console overview during a live event: the AI access line, five cards, Needs attention and Recent activity.](../images/organiser/organiser-2.png)

Work down [**Needs attention**](../glossary.md#needs-attention): each badge says what is wrong with a team.

### A team's panel

1. Under **Needs attention**, select a team. Its panel opens.
2. In the panel's **Needs attention** list, use the fix next to each badge.

![A team's panel: each Needs attention badge with its fix, then the team's AI, database and intake usage.](../images/organiser/read-the-console-overview-2.png)

From the panel you can also [change the team's AI quota](../how-to/organiser/open-a-team-and-change-its-ai-quota.md) when it shows **AI budget 80%+**, and [pause AI](../how-to/organiser/pause-ai-for-a-team-or-builder.md) for the team or one builder. **Console** > **Teams** lists every team in one table.

### Help requests

When someone selects **Get help**, a [help request](../glossary.md#help-request) arrives: the **Open help** card goes up and you get an email.

1. In the sidebar, select **Console** > **Help**, then select the request.
2. Select **Assign to me**, so the team knows someone has it, and go and help.
3. When they are unstuck, select **Resolve**.

![The Help section with one request open, showing Assign to me and Resolve.](../images/organiser/answer-help-requests-1.png)

### Alerts and spend

**Console** > **Alerts** lists problems PathCreators noticed, such as a failed setup or a team at 80% of its AI budget. The event's organisers also get each alert by email. On a quiet night it says **Nothing needs you right now**.

![The Alerts page with nothing happening, and the Chat alerts setting below it.](../images/organiser/organiser-3.png)

**Console** > **Spend** shows what each team has cost so far against its cap.

![The Spend page: each team's AI spend so far, estimated hosting, database and builds, and the most it can cost.](../images/organiser/organiser-4.png)

## 6. Keep AI open longer if the night runs over

1. On the console overview, select **Keep AI access open longer**.
2. Pick the **New closing time**.
3. Select **Keep it open**.

![The Keep AI access open longer dialog with a new closing time half an hour later.](../images/organiser/keep-ai-access-open-longer-2.png)

Builders keep working without doing anything. AI access can stay open until 24 hours after the event ends at the latest.

## 7. Close the event

1. 15 minutes before AI access closes, remind teams to push their code (`git push`).
2. Let AI access close at its time. The overview then says AI access has closed, and the event shows **Ended**.
3. The morning after, in the sidebar, select **Console** > **Close-out**, and check it says **No failures**.
4. Select **Export as CSV** and keep the file.

Here is the overview once AI access has closed:

![The console overview after AI access closed: the closing line at the top, and the latest actions under Recent activity.](../images/organiser/organiser-5.png)

An hour after AI access closes, builders are signed out and repositories become read-only: this is the [close-out](../glossary.md#close-out). Apps are removed after 14 days and databases deleted after 30. See [How to close out an event](../how-to/organiser/close-out-an-event.md).

## What you did

You created an event, set when AI is available and what each team may spend, invited people, approved teams, ran the night from the console, gave AI more time and closed the event.

## Next steps

- Read the organisers' [runbook](../../runbook/README.md): what to do in the weeks before, on the day, and the [rules for the whole event](../../runbook/timeline.md#rules-for-the-whole-event) (keep auto-approve off; no database migrations while AI access is open).
- Keep the [support playbook](../../runbook/support-playbook.md) open on the night.
- Look up single tasks in the organiser how-to guides:
  - [Create an event](../how-to/organiser/create-an-event.md) and [edit an event](../how-to/organiser/edit-an-event.md)
  - [Make invite links](../how-to/organiser/make-invite-links.md)
  - [Make a password reset link for a participant](../how-to/organiser/make-a-password-reset-link.md)
  - [Approve or reject teams](../how-to/organiser/approve-or-reject-teams.md)
  - [Read the console overview](../how-to/organiser/read-the-console-overview.md)
  - [Open a team and change its AI quota](../how-to/organiser/open-a-team-and-change-its-ai-quota.md)
  - [Pause AI for a team or a builder](../how-to/organiser/pause-ai-for-a-team-or-builder.md)
  - [Remove a member during the event](../how-to/organiser/remove-a-member-during-the-event.md)
  - [Answer help requests](../how-to/organiser/answer-help-requests.md)
  - [Read the audit log](../how-to/organiser/read-the-audit-log.md)
  - [Keep AI access open longer](../how-to/organiser/keep-ai-access-open-longer.md) and [close AI access early](../how-to/organiser/close-ai-access-early.md)
  - [Close out an event](../how-to/organiser/close-out-an-event.md)
- Understand the background: [How a build night works](../explanation/how-a-build-night-works.md).
