# How to ask for help and follow your request

When you're stuck, send a help request to your event's organisers from your team page. They see your message and how your team's setup is doing, so you don't have to explain it all.

**Who can do this:** everyone on a team

## Steps

1. On your [team page](../../glossary.md), select **Get help** at the top. The number next to it counts your team's open requests.

   ![The team page header, with the Get help button and its 2 open count highlighted.](../../images/builder/ask-for-help-1.png)

2. In **What's wrong? (optional)**, say what you were trying to do and what happened. Never paste a password or key.
3. Select **Send to the organizers**.

   ![The Get help form with a message typed in What's wrong? and the Send to the organizers button highlighted.](../../images/builder/ask-for-help-3.png)

**Result:** the page says **Sent. Your event's organizers have your request.** Your request appears under **Your team's requests** as **Open**.

![The request after sending: Open, You asked, the message you wrote, and a Sent step with its time.](../../images/builder/ask-for-help-4.png)

## Follow your request

Open **Get help** again, or the **Help** tab, any time. Each request shows where it is:

- **Open**: "Your event's organizers have it. Nobody has picked it up yet."
- **In progress**: an organiser is looking at it, for example "Sam Nasser is looking at it."
- **Resolved**: the organiser marked it as resolved.

If the organiser leaves a note, it shows under **A note from** and their name. You see your teammates' requests too, but not their messages. Here is the panel for a team with several requests:

![The Get help panel: the form, the creator doctor --send command, and the team's requests with their status.](../../images/builder/ask-for-help-2.png)

## From your terminal or Claude Code

- In Claude Code, type `/help-me`. It sends a help request with a report of your setup.
- In a terminal, run `creator doctor --send`. It checks your setup and sends the results with your request. It ends with "Sent. Your event's organisers have your request and this report."

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| "You've sent several requests in a short time, and the organizers have them all. Find an organizer in the room if it's urgent." | You've hit the limit on new requests. | Wait, or find an organiser in the room. |
| "Keep it under 2000 characters." | Your message is too long. | Shorten it. The organisers can see your setup already. |
| "Something that looked like a password or key was removed before it was kept." | PathCreators removed a secret from your message. | Nothing. If it was a real key, tell whoever made it so they can replace it. |
| "Your report wasn't sent: this computer isn't signed in to PathCreators." | `creator doctor --send` needs Creator to be signed in. | Run `creator login`, then `creator doctor --send` again, or ask an organiser in the room. |

## Related

- [Getting help](../../explanation/getting-help.md)
- [How to fix a failed deploy](fix-a-failed-deploy.md)
- [Tutorial: your first build night as a builder](../../tutorials/builder.md)
