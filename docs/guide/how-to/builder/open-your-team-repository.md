# How to open your team's repository

Your team's [repository](../../glossary.md#repository) on GitHub is the shared folder for your team's code. Accept GitHub's invitation, then let Creator download the code onto your laptop.

**Who can do this:** builders on an approved team

## Before you start

- Your GitHub username is in your intake. See [How to complete your intake](complete-your-intake.md).
- Your team leader has created the repository. Until then, the **Build** tab says "Your team leader creates the team's repository first."
- Creator is installed and signed in. See [How to install Creator and sign in](install-creator-and-sign-in.md).

## Get the code onto your laptop

1. On the **Build** tab of your [team page](../../glossary.md#team-page), under **Your team's code on your computer**, select **Open your invitation on GitHub**. You can also use the invitation GitHub emailed you.
2. On GitHub, signed in with the username from your intake, select **Accept invitation**.
3. Back on the **Build** tab, step 1 shows **Done**. Under step 2, select the copy button next to `creator setup`.

   ![Your team's code on your computer: step 1 Done, step 2 with the creator setup command and its copy button highlighted.](../../images/builder/open-your-team-repository-1.png)

4. In your terminal, paste the command and press Enter:

   ```sh
   creator setup
   ```

   Setup lists exactly what it will change, such as connecting Claude Code to PathCreators, installing the FaithTech plugin and getting your team's code repository onto this computer.

5. When it asks `Make these changes? [y/N]`, type `y` and press Enter. If your browser opens, sign in to GitHub so git can save your work as you.

**Result:** setup ends with "Your computer is ready." Your team's code is in the `PathCreators` folder in your home folder, named after the repository (for example `~/PathCreators/lamplight`). Run `creator` to start building: it opens Claude Code in that folder.

PathCreators never sees your GitHub password. Running `creator setup` again is safe: it changes nothing that is already done, and repairs anything that drifted.

## Open it on GitHub

1. On your team page, select the **Build** tab.
2. Under **Repository**, select **Open the repository on GitHub**.

   ![The Repository section, with the repository name and the Open the repository on GitHub button highlighted.](../../images/builder/open-your-team-repository-2.png)

**Result:** GitHub opens your team's repository, with its files and the history of every change. The **Actions** tab there shows each deploy.

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| "Your team leader creates the team's repository first. GitHub emails you an invitation as soon as it exists." | There's no repository yet. | Wait for your team leader to create it, or remind them. |
| "Add your GitHub username in your intake on this page (it must be your GitHub login)." | PathCreators can't invite you without your GitHub username. | Add it in your intake. GitHub sends your invitation within a minute. |
| "Your invitation goes out within a minute." | The invitation is on its way. | Check your email from GitHub in a minute. |
| "Your invitation expired (they last 7 days). Send yourself a new one." | You didn't accept it in time. | Select **Send me a new invitation**, then accept the new one. |
| "Once you've accepted, run creator setup again in your terminal." | Setup can't download the code until you accept. | Accept the invitation (steps 1 and 2), then run `creator setup` again. |
| `git push` says permission denied | You haven't accepted the invitation, or git is signed in as another GitHub account. | Run `creator doctor`: it checks Creator, git and the repository. If it doesn't help, [ask for help](../team-member/ask-for-help.md). |

To use another folder for your team's code, run `creator repo folder` with the folder after it, before `creator setup`.

## Related

- [How to deploy your app and find its address](deploy-your-app.md)
- [Tutorial: your first build night as a builder](../../tutorials/builder.md)
- [How a build night works](../../explanation/how-a-build-night-works.md)
