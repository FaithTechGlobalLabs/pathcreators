# Your first build night as a builder

In this tutorial you go from the invite your team leader sent you to your team's app, live on the internet, built with Claude. You don't need to have built anything before.

You do parts 1 to 3 at home, before the event (about 15 minutes), and parts 4 to 9 on the night. Part 10 is for afterwards.

**You need:**

- The invite from your team leader: an email, or a join link they shared.
- A laptop with macOS 13 or newer, Windows 10 or 11, or Ubuntu 22.04 or newer, and its charger.
- A GitHub account. If you don't have one, create a free one at [github.com/signup](https://github.com/signup).
- Docker Desktop on that laptop, installed at home. It's a big download. Get it at [docs.docker.com/get-docker](https://docs.docker.com/get-docker/).

## 1. Open your invite and join your team

Your invite brings you to your team's join page, where you sign in and join.

1. Open the invite link from your email or message.
2. Select **Sign in to join**.

   ![The join page for Guide Builder Team: who leads it, the event and its date, and the Sign in to join button highlighted.](../images/builder/tutorial-join-1.png)

3. Type your email address, select **Email me a code**, then type the 6-digit code from the email. The first time you sign in, this creates your PathCreators account.

   ![Check your email: the 6-digit code boxes highlighted and the Sign in button.](../images/builder/tutorial-join-3.png)

4. Select **Join team**.

   ![The join page again, now signed in, with the Join team button highlighted.](../images/builder/tutorial-join-2.png)

Your [team page](../glossary.md#team-page) opens and says **You've joined the team.** PathCreators names you after your email address. To change your name, see [Your account](../getting-started/your-account.md). If your invite was a "Set up your account" link instead, see [Open an invite link](../getting-started/open-an-invite-link.md).

## 2. Say you're a builder and do your intake

Your team needs to know you'll write code with [Claude Code](../glossary.md#claude-code), and the [intake](../glossary.md#intake) tells your team and the organisers about you and your laptop.

1. On your team page, select the **Team** tab.
2. Tick the box in the **Builds** column on your row. It changes from **Participant** to **Builder**.
3. Under **Intake and project**, select **Start your intake**.
4. Answer each step, and select **Continue** after each one: **About you**, **Your laptop**, **Your GitHub username** and **Anything we should know**.

   ![The first intake step on a phone: About you, with I've never built an app or website picked, and Continue at the bottom.](../images/builder/tutorial-intake-1.png)

5. On **Check your answers**, select **Finish**.

The page says **You're all set**. For each step in detail, see [How to complete your intake](../how-to/builder/complete-your-intake.md).

## 3. Get to know your team page

Your team page is where everything for your team is. Here is the **Overview** tab of Lamplight, a team at a live event:

![The whole Overview tab of a team page on a computer: the header with Get help, the tabs, Your next step, and four cards under Your team at a glance.](../images/builder/tutorial-team-page-1.png)

- **Your next step** says the one thing to do now. Follow it when you're not sure what's next.
- **Your team at a glance** shows your app, your [AI budget](../glossary.md#ai-budget), how long AI access stays open, and your setup.
- The tabs, in order: **Overview**, **Build** (Creator, your team's code, your app, its logs, the repository and the AI budget), **Ideas** (your team's Miro board and design inspiration), **Team** (the members and the intake) and **Help**.

Before the event, **Your checklist** on the **Overview** tab shows what's left. It updates by itself as things happen, for example when an organiser approves your team and the header changes from **Waiting for approval** to **Approved**.

It works on a phone too:

![The same team page on a phone, in the dark theme: the header, Get help, the tabs and Your next step.](../images/builder/tutorial-team-page-2.png)

## 4. Install Creator and sign in

[Creator](../glossary.md#creator) runs Claude Code on your laptop and connects it to your team's AI access. Do this once your team is approved, on the laptop you'll build with.

1. On your team page, select the **Build** tab.
2. Under **Creator on your laptop**, select your computer, then select the copy button next to the command.

   ![Creator on your laptop with the macOS tab open, the install command and its copy button highlighted.](../images/builder/install-creator-and-sign-in-1.png)

3. Open a terminal (on a Mac: press Command and Space, type Terminal, press Return), paste the command and press Enter. It looks like this, with your event's address:

   ```sh
   curl -fsSL https://<your PathCreators address>/api/creator/install.sh | sh
   ```

   The installer checks and installs Creator, then shows a code:

   ```text
   To connect this computer to your PathCreators team:

     1. Open    https://<your PathCreators address>/device
     2. Check that the page shows this code:  DXRD-BHRX
     3. Approve it, if you started this sign-in yourself.
   ```

4. In the browser page that opens, check the code matches the one in your terminal.
5. Tick **I started this sign-in myself, on my own computer**.
6. Select **Approve**.

   ![Connect this computer to your team?: the code, the tick box and the Approve button, highlighted in order.](../images/builder/install-creator-and-sign-in-2.png)

7. In your terminal, run `creator whoami`. It shows your name, your team and your event.

For Windows and Linux, and what to do if it doesn't work, see [How to install Creator and sign in](../how-to/builder/install-creator-and-sign-in.md).

## 5. Get your team's code

Your team's code lives in a [repository](../glossary.md#repository) on GitHub. Once your team leader creates it, GitHub emails you an invitation.

1. On the **Build** tab, under **Your team's code on your computer**, select **Open your invitation on GitHub**, then select **Accept invitation** on GitHub.
2. In your terminal, run:

   ```sh
   creator setup
   ```

3. Read the list of changes, then type `y` and press Enter when it asks `Make these changes? [y/N]`.

Setup ends with "Your computer is ready." Your team's code is now in the `PathCreators` folder in your home folder.

## 6. Build with Claude

[Claude](../glossary.md#claude) is your pair-builder: you describe what you want in plain words, and it writes, runs and explains the code.

1. In your terminal, run:

   ```sh
   creator
   ```

   Creator shows your team, the time left tonight and your AI budget, then opens Claude Code in your team's code folder with:

   ```text
   "Thought → Build."  What are we making today?
   ```

2. Tell Claude who your app is for and what it should do, for example: `We're making a page where our youth group can share prayer requests.`
3. Answer Claude's questions. It works one small step at a time.
4. When Claude asks permission to change a file or run a command, read what it says, and choose **Yes** if it matches what you agreed.
5. When it offers, let Claude start the app on your laptop, and open it in your browser to try it.

Two commands help while you build. Type them in Claude Code:

- `/team-status` shows your AI budget, the time left tonight and your app's address.
- `/help-me` sends a help request to the event's organisers.

## 7. Push and see your app go live

Every push to `main` [deploys](../glossary.md#deploy) your app to your team's web address. Do the first one now.

1. In Claude Code, type: `Commit and push my changes`.
2. Claude asks before pushing, because it puts the app live. Say yes.
3. On your team page, select the **Build** tab. Under **Your app**, watch **Deploying** change to **Live**. It takes a few minutes.
4. Select **Open your app**.

   ![The Your app card with your team's web address and the Open your app button highlighted.](../images/builder/deploy-your-app-1.png)

Your app is live. Anyone with the address can open it: try it on your phone, and show your team. Who will it help?

If a deploy fails, the **Overview** tab says **Your latest change didn't go live.** Your previous version stays live. See [How to fix a failed deploy](../how-to/builder/fix-a-failed-deploy.md).

## 8. Check your AI budget

Your whole team shares one AI budget for the night.

1. On the **Build** tab, find **AI budget**.

   ![The AI budget section: 95% used, three limits, and a warning that the team is close to its AI budget.](../images/builder/check-your-ai-budget-1.png)

2. Read the headline. Each limit says **OK** until it reaches 80%, then **Getting close**, and the page says **Your team is close to its AI budget.**

When it's close, commit and push what works, and ask Claude for one small thing at a time. See [How to check your AI budget](../how-to/builder/check-your-ai-budget.md).

## 9. Get help

Getting stuck is normal. An organiser can look at your team's setup and help you move on.

1. On your team page, select **Get help** at the top.

   ![The team page header with the Get help button highlighted.](../images/builder/ask-for-help-1.png)

2. Say what you were trying to do and what happened, then select **Send to the organisers**.

Your [help request](../glossary.md#help-request) shows as **Open** until an organiser picks it up. See [How to ask for help and follow your request](../how-to/team-member/ask-for-help.md).

## 10. After the event

When the event ends, AI access closes and Creator stops working with your team's AI. Your team page says so:

![Your next step after the event: The event has ended, with See what happens after the event.](../images/builder/tutorial-after-1.png)

- Your code is safe in your team's repository and on your laptop. Plain git keeps working, so you can keep committing and pushing.
- On the **Build** tab, **Creator on your laptop** now says "The event has ended, so Creator can't reach Claude for your team any more." There's nothing to install or fix.
- Select **See what happens after the event** to see, under **Hosting and after the event**, what happens to your repository, your live app and its data. Your team leader can move the repository to their own GitHub account for a while after the event.
- Your app stays online for a while for demos, then it's removed. The section says until when, and how to download a copy of its database.

## What you did

You joined your team, did your intake, installed Creator, built with Claude, put your app live, and know where to check your AI budget and get help.

## Next

- [How to open your team's repository](../how-to/builder/open-your-team-repository.md)
- [How to search design inspiration](../how-to/team-member/search-design-inspiration.md)
- [How to use the team board (Miro)](../how-to/team-member/use-the-team-board.md)
- [How to sign out a computer](../how-to/builder/sign-out-a-computer.md)
- [How a build night works](../explanation/how-a-build-night-works.md)
- [Find your way around](../getting-started/find-your-way-around.md)
