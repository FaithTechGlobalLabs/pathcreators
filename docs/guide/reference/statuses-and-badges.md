# Statuses and badges

Every status PathCreators shows, with its exact label and what it means. Badges are small coloured labels; status pills have a coloured dot (green: good, blue: in progress, amber: needs a look, red: failed, grey: waiting or over).

Some things are worded differently on different pages. Where that happens, each wording is listed.

## Team status

Whether an event organiser has accepted the team.

| Label | Colour | Meaning |
| --- | --- | --- |
| **Waiting for approval** | Blue (amber on Home) | Registered. An event organiser hasn't decided yet. |
| **Approved** | Green | Accepted. The team gets its hosting space, database and AI budget. Builders can use Creator once AI access opens. |
| **Not approved** | Red | Rejected, with a reason the leader can see. The leader can fix it; the organiser can still approve it later. Nobody gets AI access. |
| **Withdrawn** | Grey | The leader withdrew the team before the event. |

On an event's page, organisers see teams grouped under **Waiting for approval**, **Approved** and **Not approved or withdrawn**, with lines such as "Approved by …, …" or "Approved automatically, …".

## Your next step

The card at the top of the team page shows the most important thing to do now. In order of priority:

| Title | Colour | When |
| --- | --- | --- |
| **Your event manager didn't approve this team.** | Red | The team is **Not approved**. |
| **The event has ended.** | Grey | After the event. |
| **Your latest change didn't go live.** | Red | The last deploy failed. |
| **AI is paused for your team.** | Red | The team used all of its AI budget. |
| **Your team is close to its AI budget.** | Amber | 80% or more of the AI budget is used. |
| A checklist item, such as **Your intake**, **Your GitHub username**, **Your team's repository**, **Your GitHub invitation**, **Creator on your laptop** or **Your app goes live** | Plain (amber if it went wrong) | The first checklist item still to do. |
| **Your team's hosting space needs attention.** | Amber | Setting up the hosting space failed. Your organiser sees it too. |
| **You're all set.** | Green | Everything on the checklist is done. |
| **Nothing for you to do right now.** | Grey | You're waiting on someone else. |

Home shows its own short version: **Fill in your intake**, **Finish your intake**, **Waiting for approval**, **Your team wasn't approved**, **Connect Creator**, **Time to build**, **Get ready to build** or **View your team**.

## Checklist items

| Label | Colour | Meaning |
| --- | --- | --- |
| **Done** | Green | Nothing more to do. |
| **To do** | Blue | You can do it now. |
| **Waiting** | Outline | Someone or something else goes first. |
| **Needs attention** | Red | It went wrong and you can put it right. |

## Hosting space and database

Your team's hosting space, database and web address, set up after approval.

| Team page checklist | Home | Meaning |
| --- | --- | --- |
| **Set up after your team is approved** | **After approval** | The team isn't approved yet. |
| **Starting soon** | **Starting soon** | Approved; setup starts up to 3 days before AI access opens. |
| **Being set up now** | **Being set up** | Setup is running. |
| **Ready** | **Ready** | Everything is set up. |
| "Something went wrong. Your event manager can see it and will sort it out." (status strip: **Needs attention**) | **Needs attention** | A setup step failed. |
| **Closed: the event has ended** | **Closed** | The event is over. |

Organisers see more detail in **Console** > **Environments**:

| Label | Meaning |
| --- | --- |
| **Approved, not started yet** | Approved; setup hasn't started. |
| **Approved** | Approved, setup not started. |
| **Setting up** | Hosting space and database are being created. |
| **Waiting for the repository** | Set up; the leader can create the repository. |
| **Creating the repository** | The GitHub repository is being made. |
| **Ready** | Repository made, members invited. |
| **Active** | AI access is open. |
| **Closed** | AI access has ended; close-out is running. |
| **Archived** | Close-out finished. |
| **Needs attention** (the **Teams** list says **Setup failed**) | A step gave up. Use retry or repair. |
| **Being removed** | The team was withdrawn or rejected. |

Each part (**Hosting space**, **Database**, **Repository**) shows **Waiting**, **Setting up**, **Trying again**, **Done** or **Failed**.

Database size: **Database nearly full** (80% of its limit), **Database full** (read-only), and **Cleanup window, writes allowed** when an organiser lets the team delete data.

## Your app and deploys

| Team page | Home | Console | Meaning |
| --- | --- | --- | --- |
| **Setting up** | — | — | The web address isn't ready yet. |
| **Not live yet** | **Not deployed yet** | **None yet** | Nothing has been pushed to `main`. |
| **Deploying** | **Deploying** | **In progress** | A deploy is running. |
| **Live** | **Live** | **Succeeded** | The latest deploy worked and the app is online. |
| **Failed** | **Last deploy failed** | **Failed** | The latest deploy failed or stopped. An older version may still be online. |

In the deploy history, each deploy is **Deploying**, **Live** (the one online now), **Deployed** (an older one that worked), **Failed** or **Stopped** (it started and never finished).

## AI budget

Your team shares one [AI budget](../glossary.md#ai-budget), measured three ways: spend, tokens and requests. See [AI budget and access window](../explanation/ai-budget-and-access-window.md).

| Label | Where | Meaning |
| --- | --- | --- |
| **Closest limit** | Next to the spend, tokens or requests meter | The one your team will reach first. The percentage shown is this one. |
| **Getting close** | Meter | 80% or more used. |
| **Limit reached** (team page AI budget section), **Paused** (status strip) | Meter | 100% used. AI is paused for the whole team. |
| **AI budget 80%+** | Console | The team has used 80% or more. |

## AI access and event phase

| Label | Where | Meaning |
| --- | --- | --- |
| **Live**, **Upcoming**, **Past** | Events list and event page | Whether the event is on now (or AI access opened early), still to come, or over. |
| **Live now**, a date, **Ended** with a date | Home | The same, for each team or event. |
| **Open · AI closes** with a time, **Starts** with a date, **Ended** | Console event picker | Based on AI access: **Ended** once AI access closes. |
| **AI opens** with a time, **Starts** with a time, **Ended**, **AI access closed early** | Team page header | Where the event is now. **Live now** is followed by a countdown to when AI closes. |
| **Open** with time left, **Closing now**, **Closed**, **Closed early** | Team page status strip, Home | Your team's AI access. |
| **AI paused** | Event page, console | An organiser paused AI for this team or builder (**Suspend AI**). |

## Intake

| Label | Where | Meaning |
| --- | --- | --- |
| **Done** | Team page, members table | All required answers given. |
| **Started** | Team page, members table | Some answers given. |
| **Not started** | Team page, members table | No answers yet. |
| **Intake not started**, **Intake unfinished** | Your teams | The same, as a reminder on your team's card. |

Organisers see these flags in **Console** > **Who is coming**: **No GitHub username**, **GitHub not confirmed**, **Laptop not supported**, **Laptop may not work**, **Intake not finished**. In a team's members table: **Laptop not supported**, **Check laptop**.

## Help requests

| Label | Colour | What the member reads |
| --- | --- | --- |
| **Open** | Amber | "Your event's organizers have it. Nobody has picked it up yet." |
| **In progress** | Blue | "… is looking at it." |
| **Resolved** | Green | "… marked it as resolved." |

The **Get help** button shows how many of your team's requests aren't resolved yet (for example **2 open**). Organisers filter their inbox by **All**, **Open**, **In progress** and **Resolved**. See [Getting help](../explanation/getting-help.md).

## After the event (close-out)

The organisers' **Console** > **Close-out** report shows, for each team:

| Part | Labels |
| --- | --- |
| Repository | **Not closed yet**, **Being made read-only**, **Read-only, offer open**, **Moving to the leader**, **Moved to the leader**, **Kept read-only**, **Missing from the org**, **No repository**, **Failed** |
| App | **Not closed yet**, **Still online**, **Removed**, **No app**, **Failed** |
| Database | **Not closed yet**, **Being copied**, **Copy offered**, **Deleted**, **No database**, **Failed** |

The report's summary says **No failures** or how many teams have failures. Teams see the same as sentences in **Hosting and after the event** on the team page.

## GitHub repository invitations

| Team page | Console | Meaning |
| --- | --- | --- |
| **No GitHub username yet** | **No GitHub username** | The member hasn't given one in the intake. |
| **Username not confirmed** | — | GitHub hasn't confirmed the username. |
| **Not invited yet** | — | The repository doesn't exist yet, or the invitation is queued. |
| **Invitation sent** | **Invited, waiting** | Waiting for the member to accept on GitHub. |
| **Joined** | **Accepted** | The member can push. |
| **Invitation expired** | — | GitHub's invitation ran out; resend it. |
| **Couldn't invite** | **Invitation failed** | GitHub refused the invitation. |
| **Removed on GitHub** | — | Someone removed the member on GitHub. |
| **Leaving** | **Being removed** | The member left the team. |
| **GitHub account gone** | — | The GitHub account no longer exists. |

## Console attention badges

In **Console** > **Teams**, a team that needs you shows one or more of: **Setup failed**, **Repository problem**, **AI budget 80%+**, **Database nearly full**, **Asked for help**, **Waiting for approval**, **GitHub username missing**, **Invite failed**, **Invite waiting over 24 h**, **No repository**, **Builder not signed in**, **Not deployed yet**, **Last deploy failed**.

The number next to **Console** in the sidebar counts teams to approve and open help requests across your live and upcoming events.

## Alerts

| Label | Meaning |
| --- | --- |
| **Still happening** | The problem is going on now. |
| **Cleared** | It stopped. |
| **AI paused**, **Signed out** | What was done about a sign-in that looked misused. |

## Accounts, invite links and Creator sign-ins

| Label | Where | Meaning |
| --- | --- | --- |
| **On** | Account > Sign-in and security | Email code or link sign-in. Always on. |
| **Active** | Account > Your devices | The computer can use Creator now. |
| **Access ended** | Account > Your devices | The event's AI access has ended for it. |
| **Participant**, **Event manager**, **FaithTech admin**, **… for one event** | Account > Profile > Roles | Roles your account holds. |
| **Participant**, **Event manager** | Console > Invite people > Open links | Which role an open invite link gives. |
| **Pending** | Team page members table | A team email invite nobody has accepted yet. |

Used, expired and withdrawn invite links aren't listed: they disappear from **Open links**, and opening one shows **This link doesn't work**.

## System status (admins)

**API: healthy · DB: connected** means all is well. **API: degraded** or **API: unreachable** means PathCreators or its database has a problem.

## Related

- [Screens](screens.md)
- [Limits and timings](limits-and-timings.md)
- [Glossary](../glossary.md)
