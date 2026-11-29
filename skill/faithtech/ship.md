# Stages 5 and 6: Commit and deploy (put it live)

**Goal:** the change is saved to the team's repository, and live at the team's web address.

Every push to the `main` branch puts the app live, within a few minutes. There is no separate
"deploy" button to press.

## Commit: save it and send it to the team

1. **Check it works** on their laptop first ([build.md](build.md)).
2. **Look at what changed**: `git status` and `git diff --stat`. Make sure nothing secret is in
   there: no `.env` file, no password, token or key (see
   [environment.md](environment.md#keep-secrets-out)).
3. **Explain it, for a new builder**, the first time: "A **commit** saves a snapshot of your
   changes with a short note. **Pushing** sends it to your team's repository, your shared code
   folder on GitHub. And pushing to `main` puts it live."
4. **Write the message about people, not code**: "Let people share a prayer request", not
   "add POST handler".
5. **Ask before pushing**, every time, because it puts the app live:
   "Shall I commit this as 'Let people share a prayer request' and push it to main? It will
   go live in a few minutes." If the change includes a migration that loses data, it needs its
   own yes first (SKILL.md, "Always and never"): pushing runs it on the live data, and nothing
   undoes it.
6. On yes:

   ```
   git add -A
   git commit -m "Let people share a prayer request"
   git push origin main
   ```

   Use `git add` with specific files instead of `-A` if anything else is lying around. If
   git asks who they are ("Please tell me who you are"), see
   [troubleshooting.md](troubleshooting.md#on-the-laptop).

### When teammates pushed too

If the push is refused because the team's repository has newer changes:

```
git pull --rebase origin main
```

then push again. If git reports a conflict, explain it calmly ("You and a teammate both
changed the same lines"), show both versions, ask which to keep, and finish the rebase. Never
force-push.

## Deploy: watch it go live

After the push:

1. **Say what happens now**, briefly: "Now it checks your code for passwords and keys, builds
   your app and puts it live. It usually takes a few minutes. Your previous version stays live
   until the new one is ready."
2. **Watch it.** Any of these:
   - The team page on PathCreators shows **Deploying…**, then **Live** with the link.
   - `/team-status` shows the "Live app" line: "your latest change is going live", then "is
     live" (it refreshes about once a minute).
   - The **Actions** tab of the repository on GitHub shows every step. If the GitHub CLI
     (`gh`) is installed and signed in, `gh run watch` follows it in the terminal.

   Don't sit and wait: offer to start the next item from the plan, and check back in a few
   minutes. Push the next change once this one is live: if several pushes queue up, GitHub
   skips the ones in between and puts only the newest live (every commit is still checked for
   passwords and keys).
3. **Find the address.** The "Live app" line of `/team-status`, the team page, and the last
   step of the deploy ("Your app is live at https://…") all show it.
4. **If it didn't go live**, say so calmly: "Your latest change didn't go live. Your previous
   version is still live, so nothing is lost. Let's see what happened." Then go to
   [troubleshooting.md](troubleshooting.md).

## When it's live

This is the moment to celebrate, briefly and warmly: "Your app is live. Anyone with this link
can open it." Suggest they open the address and try the new change once, on a phone too. Then
pause on the purpose: "Who will this help? Who could you show it to tonight?" (Faith language
fits here, if it's natural for the team: this is a closing moment, not an error.)

Then the next step: back to the plan for the next item, and to [build.md](build.md).

## Near the end of the night

With under 30 minutes left (`/team-status` shows it, and Creator reminds you), help the team
commit and push whatever works now, so it's saved and live (the steps above, asking first).
Unfinished work can stay on the laptop, or be saved on a branch, which doesn't go live (only
`main` does):

```
git switch -c wip
git add -A
git commit -m "Work in progress: the request form"
git push origin wip
```

Then help them get ready to show it: the address, and one sentence from `docs/PLAN.md` about
who it's for. If it fits, ask the *Steward* question: who will look after this after tonight?

After the event, plain git keeps working: their code stays in their repository and on their
laptop.

## For an experienced builder

Just the facts: push to `main` deploys; `/team-status` or the Actions tab for progress; the
address is in `/team-status`. Still ask before pushing.
