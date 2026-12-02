# How to check your AI budget

Your team shares one [AI budget](../../glossary.md#ai-budget) for the night. Check how much is left, and what to do when it runs low, so Claude doesn't stop at a bad moment.

**Who can do this:** everyone on an approved team

## Steps

1. On your [team page](../../glossary.md#team-page), select the **Build** tab.
2. Under **AI budget**, read the headline, such as **95% of your AI budget used**. The line below it names the limit your team will reach first.

   ![The AI budget section: 95% used, bars for Spend, Tokens (Closest limit) and Requests, and a warning that the team is close to its budget.](../../images/builder/check-your-ai-budget-1.png)

3. Under **AI access**, check how long AI stays open tonight: the [access window](../../glossary.md#access-window).

   ![The AI access section: AI access is open until Thursday 3 December at 6:16 pm, 1 d 1 h left.](../../images/builder/check-your-ai-budget-2.png)

**Result:** you know how much of the budget is used and how much time is left. Both update every minute.

The budget has three limits: **Spend**, **Tokens** and **Requests**. AI pauses when any one of them runs out, so the headline shows the [closest limit](../../glossary.md#closest-limit). The budget is shared by everyone on the team.

In Claude Code, type `/team-status` to see the same numbers, the time left tonight and your app's address. In a terminal, run `creator status`.

## When it gets close

Under 80%, each limit shows **OK**, for example **OK · 140 of 1,500 (9%)**. At 80%, a limit shows **Getting close**, the team page says **Your team is close to its AI budget.** and your next step points to it. At 100%, the limit shows **Limit reached** and AI pauses for the whole team.

- Ask Claude for one small thing at a time, and start a new conversation for a new task.
- Commit and push what works now, so it's saved and live.
- If you need more, [ask for help](../team-member/ask-for-help.md). Only an organiser can raise the budget.

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| **AI is paused for your team.** on the team page | A limit ran out. Your code is safe in your team repo. | [Ask for help](../team-member/ask-for-help.md) if you need more. git still works: you can commit and push. |
| "PathCreators: team quota reached. …" in Claude Code | The same, seen from Claude Code. | As above. |
| "PathCreators: your team is sending AI requests too fast (all builders together). Try again in …" | Your team hit the per-minute limit. | Wait the time it says, then try again. |
| "PathCreators: your team has … AI requests running at once, the most allowed." | Too many builders' requests are running at the same time. | Try again in a few seconds. |
| "PathCreators: the build window for … has not opened yet." | AI access hasn't opened yet. | Wait for the time on **AI access**. |
| "PathCreators: event closed. …" | Tonight's AI access has ended. | Your code is safe. Plain git still works. |

## Related

- [AI budget and access window](../../explanation/ai-budget-and-access-window.md)
- [Limits and timings](../../reference/limits-and-timings.md)
- [How to ask for help and follow your request](../team-member/ask-for-help.md)
