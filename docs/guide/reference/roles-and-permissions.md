# Roles and permissions

What each role can see and do in PathCreators. Checked against the app's navigation and the server's permission checks.

## The roles

| Role | Shown in the app as | How you get it |
| --- | --- | --- |
| **[Admin](../glossary.md#admin)** | FaithTech admin | Granted by another admin on the **People and roles** page, or with a command. Never through an invite link. |
| **[Organiser](../glossary.md#organiser)** | Organiser | Granted by an admin, for every event or for one event: on the **People and roles** page, with a command, or with an **Organiser** [invite link](../glossary.md#invite-link) for a new account. |
| **[Team leader](../glossary.md#team-leader)** | Team leader | You registered the team, or the leader handed the role to you. |
| **[Builder](../glossary.md#builder)** | Builder | A team member with **I'll build with Creator** ticked. Builder access starts when the team is approved. |
| **[Team member](../glossary.md#team-member)** | Participant (on the team page), Team member | Anyone on a team who doesn't build with Claude Code. |
| **Signed in, no team** | Participant | Every account. You can register a team or join one. |

Admins can do everything an organiser can, for every event. An organiser for one event sees the **Console** and **Events** like any organiser, but acts only on that event and can't create events.

Admins and organisers have no special powers on teams. They can be on a team like anyone else; to use [Creator](../glossary.md#creator) they must be a builder on an approved team.

## What each role sees in the sidebar

| Item | Admin | Organiser | Team leader | Builder | Team member | No team |
| --- | --- | --- | --- | --- | --- | --- |
| **Home** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| **Your teams** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| **[Console](../glossary.md#console)** (and its 11 sections) | ✓ | ✓ | ✗ | ✗ | ✗ | ✗ |
| **Events** | ✓ | ✓ | ✗ | ✗ | ✗ | ✗ |
| **People and roles** | ✓ | ✗ | ✗ | ✗ | ✗ | ✗ |
| **AI gateway** | ✓ | ✗ | ✗ | ✗ | ✗ | ✗ |
| **System status** (also in the account menu) | ✓ | ✗ | ✗ | ✗ | ✗ | ✗ |

A page hidden from you in the sidebar is also closed to you if you open its address.

## Events and the console

| Action | Admin | Organiser |
| --- | --- | --- |
| Create an event | ✓ | Only organisers of every event |
| Edit an event | ✓ | Their events. Once AI access opens, only the name, team limits, spend cap and approval setting can change, and only an admin can raise the spend cap. |
| Approve or reject a team | ✓ | Their events, until the event ends |
| Close AI access early, or keep it open longer | ✓ | Their events |
| Pause or restore AI for a team or one builder (**Pause AI**) | ✓ | Their events |
| Change one team's AI quota | ✓ | Their events |
| Answer, assign and resolve help requests | ✓ | Their events |
| See alerts, spend, the audit log and the close-out report | ✓ (the audit log also has platform-wide entries) | Their events |
| Retry failed setup or close-out steps | ✓ | Their events |
| Make invite links for participants | ✓ any event | Only for events they run, and they must pick one |
| Make invite links for organisers | ✓ (locked to an email address) | ✗ |
| Make password reset links | ✓ any account | For the participants of the events they run, never for an organiser or an admin |
| See and revoke open invite links | ✓ all | The participant links of their events |
| AI gateway: upstreams, keys, prices, capacity, routing changes | ✓ | ✗ (can see which upstream served each request) |
| Grant or remove the admin or organiser role | ✓ on **People and roles** (see [How to give someone a role](../how-to/admin/give-someone-a-role.md)) or [from the command line](../how-to/admin/grant-a-role-from-the-command-line.md). PathCreators always keeps at least one admin. | ✗ |

Nobody presses a button to open AI access or to close an event: AI access opens and closes at the event's set times, and close-out runs by itself after it. See [How a build night works](../explanation/how-a-build-night-works.md).

## Teams

"Before the start" means before the event's start time. Team changes stop then.

| Action | Team leader | Builder | Team member | Signed in, no team |
| --- | --- | --- | --- | --- |
| Register a team (you become its leader) | ✗ (already on a team for this event) | ✗ | ✗ | ✓ before the start, if the event has room |
| Join a team from a team invite | ✗ (one team per event) | ✗ | ✗ | ✓ |
| Invite people (by email or join link) | ✓ before the start | ✗ | ✗ | ✗ |
| Remove a member | ✓ before the start, not themselves | ✗ | ✗ | ✗ |
| Change who builds | ✓ anyone, before the start | Own only, before the start | Own only, before the start | ✗ |
| Make someone else the leader (**Make leader**) | ✓ before the start | ✗ | ✗ | ✗ |
| Leave the team | ✗ (make someone else leader, or withdraw the team) | ✓ before the start | ✓ before the start | — |
| Withdraw the team | ✓ before the start | ✗ | ✗ | ✗ |
| Fill in the intake | Own, before the start | Own, before the start | Own, before the start | — |
| See teammates' intake answers | ✓ | Own only | Own only | ✗ |
| Write the project summary | ✓ before the start | Read only | Read only | ✗ |
| See the team page | ✓ | ✓ | ✓ | ✗ |
| Create the team's repository | ✓ | ✗ | ✗ | ✗ |
| Push code and deploy | ✓ with a confirmed GitHub username | ✓ same | ✓ same | ✗ |
| Use Creator and Claude Code | Only if also a builder | ✓ approved team, AI access open, budget left, not paused | ✗ | ✗ |
| Approve a `creator login` in the browser | Only if also a builder | ✓ approved team, not paused, before AI access closes | ✗ | ✗ |
| Ask for help on the team page | ✓ | ✓ | ✓ | ✗ |
| Ask for help from the terminal (`creator doctor --send`) | Only if also a builder | ✓ | ✗ | ✗ |
| Move the repository to their own GitHub after the event | ✓ | Can cancel the move | Can cancel the move | ✗ |
| Download the database copy after the event | ✓ | ✓ | ✓ | ✗ |

Organisers and admins can open the team page of any team at their events, and see the intake answers of its members. They can also take someone off a team at any time, with a reason; this is a command, not a button.

## Your own account

| Action | Who |
| --- | --- |
| Change your name, download your data, sign your computers out of Creator | Everyone |
| Delete your account | Everyone except admins and organisers, and except a leader of a team with other members (until the event has ended) |

## Related

- [Find your way around](../getting-started/find-your-way-around.md)
- [Statuses and badges](statuses-and-badges.md)
- [Limits and timings](limits-and-timings.md)
- [Glossary](../glossary.md#glossary)
