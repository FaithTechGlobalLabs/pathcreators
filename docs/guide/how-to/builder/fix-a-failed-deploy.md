# How to fix a failed deploy

When a push doesn't go live, your team page says **Your latest change didn't go live.** Your previous version stays live, so nothing is lost. Find the step that failed, let Claude fix it, and push again.

**Who can do this:** builders on an approved team

## Before you start

- Creator is signed in and Claude Code is open in your team's code folder (run `creator`).

## Steps

1. On the **Overview** tab of your [team page](../../glossary.md#team-page), in **Your next step**, select **See what went wrong**.

   ![Your next step in red: Your latest change didn't go live, naming the failed commit and the one still live, with See what went wrong highlighted.](../../images/builder/fix-a-failed-deploy-1.png)

   The **Build** tab opens at **App logs and errors**. If PathCreators has the failed step's log, it shows **The step that failed** and the end of its log here.

2. Under **Your app**, select **See what happened**. The deploy's run opens on GitHub.

   ![The red message The deploy of commit c8d7f0a stopped without finishing, with See what happened highlighted and Read the error here next to it.](../../images/builder/fix-a-failed-deploy-2.png)

3. On GitHub, select the step with the red cross, and copy the lines that say what went wrong.
4. In Claude Code, paste the lines and ask: `Why did my deploy fail?` Claude can also read your deploy's log and your app's logs itself.
5. When Claude has explained and fixed it, try the fix on your laptop, then ask Claude to commit and push it.
6. On the **Build** tab, check that **Your app** shows **Live**.

**Result:** your fixed version is live, and **Your next step** moves on.

**App logs and errors**, on the **Build** tab, shows what your app printed recently and, after a failed deploy, the end of its log:

![App logs and errors: a tip to ask Claude, and What your app printed recently.](../../images/builder/fix-a-failed-deploy-3.png)

## If something goes wrong

The failed run, or **The step that failed**, says one of these:

| You see | What it means | What to do |
| --- | --- | --- |
| "A password, token or key is in your code" | The deploy's secret check found one. The value is hidden in the log. | Ask Claude to take it out, then push again. Tell whoever made the key so they can replace it: it stays in the history. |
| "The secret check couldn't run" | A hiccup in the check, not your code. | On GitHub, in your repository's **Actions** tab, select **deploy**, then **Run workflow**. |
| "A database migration failed, so the new version didn't start" | A file in `migrations/` didn't work. Nothing in that file was kept. | Ask Claude to fix that file, try it on your laptop, then push again. |
| "Your app didn't start" | The new version crashed or never answered. The run shows the last lines it printed. | Paste those lines into Claude Code. Its migrations did run, so further database changes go in a new file. |
| "read-only transaction" | Your app's database is over its size limit. | [Ask for help](../team-member/ask-for-help.md): an organiser can arrange a cleanup or a higher limit. |
| "missing the Actions secret PC_KUBECONFIG" | Your repository is missing a setting from PathCreators. It's not your code. | [Ask for help](../team-member/ask-for-help.md). |
| "stopped without finishing" (team page) | The run was cancelled or lost its connection. | Open the run. If nothing in it failed, run it again: **Actions** > **deploy** > **Run workflow**. |

If you've tried twice and it still fails, [ask for help](../team-member/ask-for-help.md). In Claude Code, `/help-me` sends your request with a report of your setup.

## Related

- [How to deploy your app and find its address](deploy-your-app.md)
- [How to ask for help and follow your request](../team-member/ask-for-help.md)
- [Getting help](../../explanation/getting-help.md)
