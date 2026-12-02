# How to deploy your app and find its address

Every push to your repository's `main` branch puts your app live at your team's web address, a few minutes later. There's no separate deploy button.

**Who can do this:** builders on an approved team

## Before you start

- Your team's code is on your laptop. See [How to open your team's repository](open-your-team-repository.md).
- Your change works on your laptop. Claude Code can start the app there for you.
- No password, token or key is in your code. Every deploy checks for them and stops if it finds one.

## Steps

1. In Claude Code, ask: `Commit and push my changes`. Claude shows what changed and asks before pushing, because pushing to `main` puts the app live.
2. Say yes. Claude commits, pushes and follows the deploy until it's live, or tells you what went wrong.
3. On your [team page](../../glossary.md#team-page), select the **Build** tab. Under **Your app**, the state changes from **Deploying** to **Live**.
4. Select **Open your app**.

   ![The Your app card: its state, your team's web address with a copy button, and the Open your app button highlighted.](../../images/builder/deploy-your-app-1.png)

**Result:** your app opens in a new tab. Anyone with the address can open it. To share it, select the copy button next to the address. Try it on your phone too.

Your app's address is also on the **Overview** tab, in **Your team at a glance**, and in Claude Code: type `/team-status`.

![Your team at a glance: the Your app card with its state and address, then AI budget, AI access and Setup.](../../images/builder/deploy-your-app-3.png)

**Recent deploys** lists every push, newest first: **Live** is the one people see, **Deployed** is an older one that worked, **Failed** or **Stopped** didn't go live. **Log** opens that deploy's run on GitHub.

![Recent deploys: a Stopped deploy at the top, then Live, Failed and two Deployed, each with its commit, message, author and a Log link.](../../images/builder/deploy-your-app-2.png)

### Push without Claude

In a terminal, in your team's code folder:

```sh
git add -A
git commit -m "Let people share a prayer request"
git push origin main
creator deploy-status --wait
```

`creator deploy-status --wait` follows your push. It ends with `✓ Live: <commit> is live at https://…`, or says the change didn't go live and why.

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| **Failed**, and "Your latest change didn't go live." on the **Overview** tab | The deploy stopped at a step. Your previous version is still live, so nothing is lost. | See [How to fix a failed deploy](fix-a-failed-deploy.md). |
| **Setting up**, and "PathCreators is setting up your team's web address. It appears here when it's ready." | Your team's hosting space isn't ready yet. | Wait. Your checklist shows when it's ready. |
| **Not deployed yet**, and "Push a change to main and your app goes live here within a few minutes." | Nobody has pushed to `main` yet. | Push your first change (steps 1 and 2). |
| "The event has ended, so nothing new goes live here. Your code is safe in your team's repository." | The event is over, so pushes no longer deploy. | Nothing. Keep working in your repository if you like. |
| `git push` is refused because the repository has newer changes | A teammate pushed first. | Run `git pull --rebase origin main`, then push again. Or ask Claude to do it. |
| "Please tell me who you are" from `git commit` | git doesn't know your name yet. | Ask Claude to set it up, or run `git config --global user.name "Your Name"` and `git config --global user.email "the-email-you-use-on-github"` once. |
| You pushed several times quickly | GitHub puts only the newest push live. Every push is still checked for passwords and keys. | Wait for the newest one to show **Live**. |

Only `main` goes live. To save unfinished work without putting it live, ask Claude to push it to another branch.

## Related

- [How to fix a failed deploy](fix-a-failed-deploy.md)
- [Statuses and badges](../../reference/statuses-and-badges.md)
- [Tutorial: your first build night as a builder](../../tutorials/builder.md)
