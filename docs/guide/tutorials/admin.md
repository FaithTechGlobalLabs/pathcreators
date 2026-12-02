# Set up PathCreators for your organisation's events

In this tutorial you get PathCreators ready for your organisation's build nights, as a FaithTech [admin](../glossary.md#admin). You sign in, invite an organiser, connect [Claude](../glossary.md#claude) through the AI gateway, set prices, check routing and capacity, make invite links, watch system status, and read the spend and close-out report after an event.

It takes about an hour the first time. At the end, organisers can run events and builders' Claude requests go through accounts you control, at prices you set.

**Who this is for:** FaithTech admins.

## Before you start

- The platform team has PathCreators running for your organisation, and you know its address.
- You have keys for the AI provider accounts you'll use, for example an Anthropic API key, and their prices and rate limits.
- You have the email address of one organiser to invite.

## 1. Sign in to your admin account

Admin can't be given with an invite link. Another admin gives it to you on the **People and roles** page. For the very first admin, the platform team runs one command:

```sh
kubectl -n pathcreators-system exec deploy/pathcreators-api -- \
  python -m pathcreators.domain.users grant --email you@example.org --role admin
```

1. Open PathCreators and select **Email me a link or code**.
2. Enter your email address, then sign in with the link or 6-digit code from the email. See [Sign in](../getting-started/sign-in.md).
3. Check the sidebar. Under **Admin**, you see **People and roles**, **AI gateway** and **System status**.

![The admin's home page: events they run, and the sidebar's Admin group with People and roles, AI gateway and System status.](../images/admin/admin-1.png)

Your home page lists every event, with what needs you. As an admin you can do everything an organiser can, too: [Roles and permissions](../reference/roles-and-permissions.md).

## 2. Invite an organiser

[Organisers](../glossary.md#organiser) create and run events from the [console](../glossary.md#console); the app calls their role **Organiser**. You invite them with an **Organiser** [invite link](../glossary.md#invite-link) that only they can use.

1. In the sidebar, select **Console** > **Invite people**.
2. In **They join as**, choose **Organiser**.
3. Enter **Their email address**.
4. Under **Event**, choose **Every event**, so they can create events.
5. Select **Make the link**, then **Copy link**, and send it to them in a private message.

The organiser opens the link, chooses a password, and is ready. Details and choices: [How to invite an organiser](../how-to/admin/invite-an-organiser.md). Someone who already has an account gets the role on the **People and roles** page instead: [How to give someone a role](../how-to/admin/give-someone-a-role.md).

## 3. Connect Claude: keys and upstreams

Builders never get an AI key. Their requests go through the [AI gateway](../glossary.md#ai-gateway), which signs them with your keys and sends them to an [upstream](../glossary.md#upstream): one provider account.

1. In the sidebar, select **AI gateway**.

   ![The AI gateway page on the Upstream pool tab, with two upstreams at tiers 1 and 2, both Not checked yet, and the Add upstream button.](../images/admin/admin-2.png)

2. On the **Keys** tab, select **Add key**, and save your first provider key. See [How to add an AI provider key](../how-to/admin/add-an-ai-key.md).
3. On the **Upstream pool** tab, select **Add upstream**, and add an upstream that uses that key at **Tier** 1. See [How to add an AI upstream](../how-to/admin/add-an-ai-upstream.md).
4. Optionally, add a second upstream at **Tier** 2. It takes over by itself, within seconds, when tier 1 fails.
5. Select the **Change log** tab. It lists what you added, with your name.

![The Change log tab: the latest changes to upstreams, keys and prices, each with when and who.](../images/admin/admin-3.png)

## 4. Set the prices

PathCreators counts each team's AI spend with your prices, in US dollars per million tokens.

1. Select the **Prices** tab.
2. Check that every model your events allow has a price **In effect**. The `*` row is charged for any model without its own price.
3. If a price is missing or wrong, select **Add price** and add the right one. See [How to set and schedule model prices](../how-to/admin/set-and-schedule-model-prices.md).

Hosting, database and build prices are estimates until you confirm them on the command line: [How to confirm hosting and build prices](../how-to/admin/confirm-hosting-prices.md).

## 5. Check routing and capacity

1. Select the **Capacity** tab, then **Edit limits** on each upstream, and enter its account's requests and tokens per minute.
2. Check the **Capacity** table: **AI requests per hour** and **AI tokens per hour** now come from **Upstream limits**.
3. In the sidebar, select **Console** > **AI routing**, and choose an event at the top right.
4. Under **Routing for <event>**, check that **Serves this event?** says "Yes" for the upstreams you expect.

Each event uses every enabled upstream at its own tier until you give it its own routing. See [How to read the routing and capacity tabs](../how-to/admin/read-routing-and-capacity.md).

## 6. Make invite links for participants

Organisers usually invite their own participants, but you can too, for any event or none. The form is the same one organisers use: [How to make invite links for people](../how-to/organiser/make-invite-links.md).

1. In the sidebar, select **Console** > **Invite people**, and choose the event at the top right.
2. Keep **They join as** on **Participant**.
3. For one person, keep **Someone specific (recommended)** and enter their address. For a group, select **Anyone you hand it to** and enter **How many links**.
4. Select **Make the link** or **Make links**, copy each link, and send each person their own, privately.

![Make invite links for an upcoming event: Participant, Anyone you hand it to selected, 5 links, working for 7 days.](../images/admin/admin-4.png)

Links you lose or no longer need can be revoked: [How to revoke an unused invite link](../how-to/admin/revoke-an-invite-link.md).

## 7. Watch system status

1. In the sidebar, select **System status**.
2. Check it says "API: healthy · DB: connected".

![The System status page: API healthy and DB connected, with the version, environment and database schema revision.](../images/admin/admin-5.png)

Keep it open on event nights: it checks every 15 seconds. See [How to check system status](../how-to/admin/check-system-status.md). For who did what, use [the audit log](../how-to/organiser/read-the-audit-log.md).

## 8. After the event: spend and the close report

1. In the sidebar, select **Console** > **Spend**, and choose the event at the top right.
2. Read what each team cost: **AI so far**, then **Hosting**, **Database** and **Builds** (estimates until confirmed), and the **Event total**.

   ![The Spend page of an event: the spend cap, an Estimate badge, and AI, hosting, database and build costs for each team and the whole event.](../images/admin/admin-6.png)

3. When the event has ended, in the sidebar, select **Console** > **Close-out**.
4. Check what happened to each team's repository, app and database. A failed step shows under **Problems** with **Retry**.
5. Select **Export as CSV** to keep a copy.

![The Close-out page of an ended event: teams finished, repositories moved, apps removed and databases deleted, and each team's outcome.](../images/admin/admin-7.png)

## What you did

You signed in as an admin, invited an organiser (or gave someone the role), connected Claude through your own keys and upstreams, set prices and capacity, checked an event's routing, made invite links, and know where to look during and after an event.

## Next

- [How to rotate or retire a key](../how-to/admin/rotate-or-retire-a-key.md), before your keys get old.
- [How to remove an upstream safely](../how-to/admin/remove-an-upstream.md), when you stop using an account.
- [How to make a password reset link for someone](../how-to/admin/make-a-password-reset-link.md), when an organiser forgets their password.
- [How a build night works](../explanation/how-a-build-night-works.md) and [AI budget and access window](../explanation/ai-budget-and-access-window.md).
