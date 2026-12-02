# Getting help

On a build night, the people who can unblock a team are the event's organisers. A [help request](../glossary.md#help-request) is how a team reaches them, from the team page or from the terminal, without anyone having to explain the team's whole setup.

## How a request travels

1. **Someone on the team asks.** Any team member can select [**Get help**](../glossary.md#get-help) on the [team page](../glossary.md#team-page), say what's wrong (optional) and select **Send to the organisers**. A builder can also run `creator doctor --send` in the terminal, which sends their laptop's check results (the [doctor report](../glossary.md#doctor-report)) with the request.
2. **PathCreators adds the context.** With each request, the organisers see the team, where the event is in its AI window, the hosting space and its parts, the repository and the app's address. So "it doesn't work" is often enough to start.
3. **The organisers are told.** The request appears in **Console** > **Help** for the event's organisers, who also get an email. The **Console** badge in the sidebar counts open requests.
4. **An organiser picks it up.** They assign it to themselves or another organiser, and it becomes **In progress**. The team page shows who is looking at it, and the person who asked gets an email.
5. **It's resolved.** The organiser marks it **Resolved**, usually with a short note. The person who asked sees the note on the team page and gets it by email.

![The Get help panel: a message box, Send to the organisers, the creator doctor --send command, and the team's requests with their status.](../images/shared/getting-help-1.png)

## The statuses

| Status | What it means | What the team sees |
| --- | --- | --- |
| **Open** | Sent; nobody has picked it up yet. | "Your event's organisers have it. Nobody has picked it up yet." |
| **In progress** | An organiser is on it. | "… is looking at it." |
| **Resolved** | The organiser closed it. | "… marked it as resolved.", with their note if they wrote one. |

Everyone on the team sees the team's requests: their own in full, a teammate's by who asked and where it is. The **Get help** button shows how many aren't resolved yet.

## What organisers see

**Console** > **Help** lists every request for the event, newest and open first, filtered by **All**, **Open**, **In progress** and **Resolved**. Opening one shows the message, **Assign to me**, **Resolve**, **Assigned to**, **Status** and **Note for the member**. **Show the team context and doctor report** has the team's setup and, from `creator doctor --send`, the laptop's check results.

![Console Help requests: a list of requests with Open, In progress and Resolved, and the selected request with Assign to me and Resolve.](../images/shared/getting-help-2.png)

A request can be assigned only to the event's organisers or an admin.

## Keeping secrets out

Requests are read by people, so PathCreators removes anything that looks like a password, key or token from the message and the check results before keeping them. If it removed something from your message, your request says so. The panel also says: "Never paste a password or key."

## Limits

Each person can send 5 requests an hour. After that, the panel asks you to find an organiser in the room. Messages are up to 2,000 characters. Requests are deleted 30 days after the event.

Help requests are for being stuck on the night. For a problem with your account or a password, ask your organiser directly.

## Related

- [How to ask for help](../how-to/team-member/ask-for-help.md)
- [How to answer help requests](../how-to/organiser/answer-help-requests.md)
- [Find your way around: Find Get help](../getting-started/find-your-way-around.md#6-find-get-help)
- [Statuses and badges: help requests](../reference/statuses-and-badges.md#help-requests)
- [How a build night works](how-a-build-night-works.md)
