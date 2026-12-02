# How to ask for help and follow your request

When you're stuck, send a [help request](../../glossary.md#help-request) to your event's [organisers](../../glossary.md#organiser) from your [team page](../../glossary.md#team-page), then follow it until it's resolved. They see your message and how your team's setup is doing, so you don't have to explain it all.

**Who can do this:** everyone on a team: builders, other team members and the team leader.

## Before you start

- [Join your team](join-a-team.md).
- If it's urgent and you're at the event, you can also find an organiser in the room.

## Steps

1. At the top of your team page, select **Get help**. It's there on every tab. While your team has requests waiting, the button shows how many, like **2 open**.

   ![The top of the team page with the Get help button and its 2 open count highlighted.](../../images/team-member/ask-for-help-1.png)

2. In **What's wrong? (optional)**, say what you were trying to do and what happened. Never paste a password or key.
3. Select **Send to the organisers**.

   ![The Get help drawer with a question typed in and Send to the organisers highlighted.](../../images/team-member/ask-for-help-2.png)

**Result:** you see "Sent. Your event's organisers have your request." Your request appears under **Your team's requests**, marked **Open**.

![The Get help drawer after sending: the green Sent message and the new request marked Open.](../../images/team-member/ask-for-help-3.png)

## Follow your request

Open **Get help** again, or select the **Help** tab, any time. The list shows requests that aren't resolved first, newest first, and updates by itself. Each request shows where it is:

| Status | What it means |
| --- | --- |
| **Open** | "Your event's organisers have it. Nobody has picked it up yet." |
| **In progress** | An organiser is looking at it, and the request says who, for example "Sam Nasser is looking at it." |
| **Resolved** | The organiser marked it as resolved. |

If the organiser leaves you a note, it shows under **A note from** and their name, for example "A note from Sam Nasser:".

![A resolved request: Sam Nasser picked it up and resolved it, with his note below the message.](../../images/team-member/ask-for-help-4.png)

You also see your teammates' requests, with who asked, the status and the history, so you know if someone already asked. Their message and the organiser's note to them stay private to the person who asked. If a teammate's request has been **Open** for a while, find an organiser in the room.

## From your terminal or Claude Code

If you're a [builder](../../glossary.md#builder), you can also ask from your laptop. Both send a report of your setup with the request:

- In [Claude Code](../../glossary.md#claude-code), type `/help-me`.
- In a terminal, run `creator doctor --send`. It checks your setup and ends with "Sent. Your event's organisers have your request and this report."

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| "You've sent several requests in a short time, and the organisers have them all. Find an organiser in the room if it's urgent." | You can't send another request for now. | Wait, or find an organiser in the room. |
| "Keep it under 2000 characters." | Your message is too long. | Shorten it. The organisers can see your setup already. |
| "Something that looked like a password or key was removed before it was kept." | Part of your message looked like a secret, so PathCreators removed it. | Nothing. If it was a real key, tell whoever made it so they can replace it. |
| "We couldn't load your team's help requests." | The page couldn't reach PathCreators. | Close **Get help** and open it again. |
| "Your report wasn't sent: this computer isn't signed in to PathCreators." | `creator doctor --send` needs [Creator](../../glossary.md#creator) to be signed in. | Run `creator login`, then `creator doctor --send` again, or ask an organiser in the room. |
| No **Get help** button | Your team was withdrawn. | Ask an organiser in person. |

## Related

- [Getting help](../../explanation/getting-help.md)
- [How to fix a failed deploy](../builder/fix-a-failed-deploy.md)
- [Your first build night as a team member](../../tutorials/team-member.md)
- [Your first build night as a builder](../../tutorials/builder.md)
