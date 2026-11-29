# Voice and copy guide for new builders

> **Story:** E03.S1.T3. **Covers:** TBX-03 (explain each tool and *why*), NFR-08 (beginner-first), and the Creator voice in CRT-02, CRT-05 and CRT-07.
> **Applies to:** the PathCreators web app, the Creator terminal app (`creator`), the FaithTech Claude Code plugin (welcome, hooks, output style), emails and help text.
> **Grounded in:** Pathfinder's own UI copy, read from its public bundle and screens (sources in [`pathfinder-brand-guide.md`](./pathfinder-brand-guide.md), §11). Pathfinder quotes are marked **PF** and faithtech.com quotes **FT**.

## Who we are writing for

Write every screen and terminal line for **Maya**: she has never written code, she has a free evening, and she has an idea for a prayer-request app. If Maya understands it, Daniel (the experienced builder) will too, and he can skip ahead. Grace never opens a terminal, so web copy must never assume she will. Sam (the event manager) needs facts fast, so console copy can be denser, but still plain.

The test from NFR-08: **a builder who has never built gets from the team page to a working Claude Code session by copy-pasting one command.** Every word on that path either helps her do that or gets cut.

---

## 1. Five voice principles

### 1.1 Purpose first

Say **why** before **how**. Pathfinder opens with purpose, not features:

> PF: "Building technology redemptively in the Way of Jesus. Follow this program with your team to build transformative technology while being transformed as builders together."
>
> FT: "Build technology in the way of Jesus."

| Do | Don't |
| --- | --- |
| **Claude Code is your AI pair-builder.** You describe what you want in plain words, and it writes and explains the code with you. | Claude Code is an agentic CLI coding tool with MCP support. |
| Create your team's repository: one shared place where everyone's code is saved, so nobody's work gets lost. | Create repository. |
| Before we write code: who is this for, and why does it matter to them? | Let's scaffold the project. |

### 1.2 Plain words

Short sentences. Everyday words. One idea per sentence. Explain a technical word **the first time** it appears, then use it consistently. Pathfinder's UI strings are short and verb-led:

> PF: "Sign in to continue your program" · "Send reset link" · "Continue Module {{n}}" · "Back to dashboard"

Aim for a reading age of 11 to 13 (around grade 6 to 8). If a sentence has a comma *and* a technical word, split it.

| Do | Don't |
| --- | --- |
| Copy this line, paste it into your terminal, and press Enter. | Execute the bootstrap script in your shell. |
| Your app is live. Anyone with this link can open it. | Deployment succeeded to the team namespace ingress. |
| We couldn't reach PathCreators. Check your internet connection, then try again. | ECONNREFUSED 443 |

### 1.3 Together

Use **you** for the builder, **your team** for the group, and **we** for PathCreators and FaithTech. Pathfinder speaks to teams, not lone users:

> PF: "Create an account to join your team" · "Track your team's progress through the Create program." · "Your team Miro board is ready."

| Do | Don't |
| --- | --- |
| Your team has 2 h 50 m left tonight. | Session expires in 10,200 seconds. |
| We've set up your team's hosting space and database. | The system has provisioned resources. |
| Daniel hasn't accepted the GitHub invite yet. | 1 member pending. |

### 1.4 Calm and kind when things break

Name what happened, never blame the person, and give **one** next step. Pathfinder already does this well:

> PF: "This reset link has expired or was already used. Request a new one."
>
> PF: "No problem — you can add your team and challenge from the dashboard as soon as it's formed."
>
> PF: "Not quite ready" / "1 answer still needs attention before you can submit."

| Do | Don't |
| --- | --- |
| That GitHub username doesn't exist. Check the spelling, or find it at github.com/settings/profile. | Invalid username. |
| Not quite ready: add a GitHub username for 1 more teammate. | Error: validation failed. |
| Your team has used its AI budget for tonight. Ask Sam (your event manager) if you need more. | 429 Too Many Requests |

Avoid "Oops", "Uh-oh" and a bare "Something went wrong". Pathfinder uses all of these in places (its 404 says "Oops! Page not found"). For a beginner who is stuck, they sound like a shrug. Say what happened instead.

### 1.5 Humble and honest, with faith that fits naturally

FaithTech's pillars include *"People over products"* and *"Don't take ourselves too seriously"* (PF, leader guide). So: no hype, no exclamation-mark marketing, no promises the tools can't keep. Faith language belongs where it is true and natural: the purpose of the night, the Create Cycle, welcome and closing moments. It does not belong in error messages or settings.

| Do | Don't |
| --- | --- |
| Welcome to Build Night Beirut. Tonight your team builds something for the people you care about. | Unleash the power of AI to 10× your Kingdom impact!!! |
| Your app is live. Take a moment: who will this help? | 🎉🚀 Crushed it! |
| Creator · runs Claude Code | Creator, the FaithTech AI (no mention of Claude Code) |

**Attribution (CRT-07).** Always say Creator is *runs Claude Code* (Anthropic's wording; never "powered by"). Never imply Anthropic endorses PathCreators, and never hide that Claude Code runs underneath.

---

## 2. Tone by moment

The voice stays the same; the tone shifts with the moment.

| Moment | Tone | Example |
| --- | --- | --- |
| First visit / welcome | Warm, purposeful, short | "Welcome, Maya. Your team, Lamplight, is building tonight. Here's what to do first." |
| Setting up | Step by step, reassuring, shows progress | "Step 2 of 4 · Signing you in. A browser window will open; come back here when it says you're done." |
| Waiting | Honest about time | "Creating your repository. This usually takes under a minute." |
| Success | Brief, then point to what's next | "Repository created. Everyone on your team has been invited. Next: run the installer." |
| Problem | Calm; what happened / why / what to do | See §4. |
| Event closing | Gentle heads-up, early | "30 minutes left tonight. Commit and push your work so it's saved." |
| After the event | Grateful, clear about what stays | "Tonight's access has ended. Your code is safe in your repository and on your laptop." |

Exclamation marks: at most one, and only for genuine celebration. Pathfinder does the same ("You're all set!", "Team set up!").

---

## 3. Explaining tools: the purpose pattern (TBX-03)

Every tool on the team page and in the quick-start gets three short parts, in this order:

1. **What it is**, in one sentence with no jargon.
2. **Why you'd use it tonight**: the purpose.
3. **What to do now**: one action.

| Tool | What it is | Why you'd use it | Do now |
| --- | --- | --- | --- |
| **Creator (Claude Code)** | Your AI pair-builder. You chat with it in plain words, and it writes, runs and explains code on your laptop. | So you can turn your idea into a working app tonight, even if you've never coded. | **Install Creator**: copy one line into your terminal. |
| **Terminal** | The text window on your computer where you type commands. On Mac it's called Terminal; on Windows, PowerShell. | Creator runs there. You only need to paste one line. | Open it: we'll show you how for your computer. |
| **Repository** (on GitHub) | Your team's shared folder for code, with a history of every change. | So everyone's work is saved in one place and nothing gets lost. | **Create repository**: one click, and everyone is invited. |
| **GitHub invite** | An email from GitHub that lets you into your team's repository. | You can't save your work to the team until you accept it. | **Accept the invite** in your email, or use the link here. |
| **Live app** | Your app on the internet, with its own address and its own database. | So you can share what you built and demo it tonight. | Ask Creator to "commit and push my changes" when you're ready. |
| **Mobbin** (design inspiration) | A library of real app screens from well-known apps. | To see how others solved the same screen before you design yours. | Open it here. (Coming: `/inspire` in Creator, with E10.) |
| **Miro** (team board) | A shared whiteboard for sticky notes and sketches. | To agree on the idea and the first screen before anyone writes code. | **Open your team board.** |
| **AI budget** | How much of FaithTech's shared AI time your team can use tonight. | It's shared fairly, so every team gets enough. | Nothing to do. Check it on this page or with `/team-status`. |

**Commands inside Creator** are `/team-status` (team, AI budget, time left, the live app) and `/help-me` (a help request to a person on the event team). `/inspire` (design inspiration) is coming with E10; don't name it in copy until it ships. Shipping is a request in plain words ("commit and push my changes"), not a command.

**Terms to use, and terms to avoid** (in user-facing copy; engineers can keep the precise word in code):

| Say | Avoid | First-use explanation, if needed |
| --- | --- | --- |
| sign in | log in, authenticate | |
| set up | provision, bootstrap, configure | |
| AI budget | quota, tokens, credits, rate limit | "your team's share of AI time tonight" |
| hosting space | namespace, pod, cluster | "where your live app runs" |
| put it live / publish (also **ship**, the command) | deploy, CI/CD, pipeline | "deploy (put it live)" on the console only |
| repository | repo (fine after first use), remote | "your team's shared code folder" |
| commit and push | sync, upload | "save your changes and send them to the team" |
| access key (never shown) | builder token, JWT, credential | Only in `doctor` output and support text |
| event / build night | window, tenant | "time left tonight" instead of "window remaining" |
| team page | dashboard (Pathfinder's word for its own page) | |

Capitalise Pathfinder's own names exactly as Pathfinder does: **Create**, **Create Cycle**, **Lament**, **Discern**, **Build**, **Steward**, **Pathfinder**, **FaithTech**. Write **PathCreators** and **Creator** as single words with capitals as shown, and write `creator` in code formatting when it means the command.

---

## 4. Error messages: what happened, why, what to do next

Every error, on the web or in the terminal, has the same three parts:

1. **What happened**, in plain words, as the first line or the heading.
2. **Why**, if we know it and it helps. One short sentence. Skip it if it's just noise.
3. **What to do next**: one action, as a button, a link or a command on its own line.

Then, only where it helps someone helping you: a short **reference** (`Ref: PC-GH-404`). Never a stack trace.

**Rules**

- Never blame the person ("you entered an invalid…"). Describe the situation ("That username doesn't exist…").
- Never show raw codes (`401`, `ECONNREFUSED`) as the message. Put them in the reference or the `doctor` report.
- **Never print a secret**, access key or token, not even partly.
- Keep the person's input when a form fails. Put the message next to the field it's about, and say how many fields need attention (Pathfinder: "{{count}} answers need attention.").
- If we can fix it ourselves, do it, and say so ("Creator updated the FaithTech plugin to v1.2.").
- If the only fix is a person, name the role and how to reach them ("Ask your event manager, Sam: **Get help**").

### 4.1 Web examples

| Situation | Message |
| --- | --- |
| GitHub username not found (intake) | **That GitHub username doesn't exist.** Check the spelling. You can find yours at github.com/settings/profile. |
| Teammate hasn't accepted invite (team page) | **Daniel hasn't accepted the GitHub invite.** He can't save code to the team until he does. **[Resend invite]** |
| Repository creation failed | **We couldn't create your repository.** GitHub didn't respond in time. Your team's details are saved. **[Try again]** · Ref: PC-REPO-TIMEOUT |
| AI budget at 80% | **Your team has used 80% of tonight's AI budget.** You can keep building; it's a heads-up so you can plan. |
| AI budget used up | **Your team has used tonight's AI budget.** The AI pair-builder will pause until your event manager adds more. **[Ask for more]** |
| Live app failed to build | **Your latest change didn't go live.** The build stopped at the "install packages" step. Your previous version is still live. In Creator, say "my change didn't go live" and Claude will help you see what went wrong and fix it. |
| Pathfinder sign-in failed | **We couldn't sign you in with Pathfinder.** This sometimes happens if the sign-in page was open too long. **[Sign in again]** |
| Not a member of any team | **You're not on a team for this event yet.** Ask your team leader to invite you, using the email address you signed in with. |
| Event not started | **Tonight's build hasn't started yet.** It opens at 6:30 pm. Here's what to finish before then: |
| Event closed | **Tonight's event has ended, so AI access is closed.** Your code is safe in your repository and on your laptop. |
| Page not found | **We can't find that page.** It may have moved. **[Go to your team page]** |
| Unexpected error (catch-all) | **This didn't work, and it's on our side.** Please try again in a minute. If it keeps happening, **[Get help]** and we'll see what went wrong. · Ref: PC-7F3A |

### 4.2 CLI examples (Creator)

**Terminal rules**

- One status symbol per line, and **never colour alone**: `✓` done · `!` needs your attention · `✕` failed · `›` a command to run. Use plain ASCII (`OK`, `!`, `X`, `>`) where the terminal can't show Unicode.
- Colour: the banner frame and highlights in Pathfinder yellow; everything else in the terminal's default colours, so it stays readable on light and dark themes. Respect `NO_COLOR`.
- Keep lines to 80 columns or fewer. Put any command the person should run **on its own line**, so it copies cleanly.
- Say what is happening before slow steps ("This takes about a minute.").
- Exit non-zero on failure. The last line always says what to do next.

**`creator setup` (happy path)**

```text
$ creator setup
PathCreators · Creator  —  runs Claude Code

Here's what setup will do on this computer:
  • sign you in with your Pathfinder account (in your browser)
  • install Claude Code, the FaithTech plugin and skill
  • connect design inspiration (Mobbin)
  • copy your team's code to ~/lamplight
You can undo all of it later with:  creator uninstall

Continue? [Y/n] y

✓ Signed in as Maya · Team Lamplight · Build Night Beirut
✓ Claude Code installed
✓ FaithTech plugin v1.2 and skill installed
✓ Mobbin connected
✓ Team code copied to ~/lamplight

You're all set. To start building, run:
  › creator
```

**Device sign-in (no password in the terminal, INS-02)**

```text
Step 1 of 4 · Sign in
A browser window will open. If it doesn't, go to:
  pathcreators.faithtech.com/device
and enter this code:  KQ7M-2XWD
Waiting for you to finish signing in…
```

**GitHub invite not accepted (INS-06)**

```text
! You haven't accepted your team's GitHub invite yet.
  You need it to save your work to the team.
  Accept it here, then run setup again:
  › https://github.com/faithtech/lamplight/invitations
```

**No internet / PathCreators unreachable**

```text
✕ Creator couldn't reach PathCreators.
  Check that you're connected to the internet (try opening any website).
  Then run:
  › creator doctor
```

**Event window closed (CRT-02, GW-07)**

```text
✕ Tonight's event has ended, so AI access is closed.
  Your code is safe in ~/lamplight and in your team's repository.
  Plain git keeps working, so you can still commit and push.
```

**AI budget used up (GW-02)**

```text
! Your team has used tonight's AI budget.
  The AI pair-builder is paused until your event manager adds more.
  To ask for more, press Get help on your team page,
  or type /help-me inside Creator.
```

**Plugin out of date (fixed automatically, CRT-06)**

```text
✓ Updated the FaithTech plugin to v1.3 (tonight's version).
```

**Unsupported system (NFR-09)**

```text
✕ This computer runs macOS 11. Creator needs macOS 13 or newer.
  You can still help your team on the web: Miro, design, testing.
  Ask your event manager about a loan laptop:
  press Get help on your team page.
```

**`creator doctor`**

```text
$ creator doctor
Checking your setup…
✓ Signed in            Maya · Team Lamplight
✓ PathCreators         reachable
✓ AI budget            66% left · 2 h 50 m left tonight
✓ FaithTech skill      v1.2 (tonight's version)
✓ Mobbin               connected
! GitHub invite        not accepted yet
                       › https://github.com/faithtech/lamplight/invitations
✓ Team code            ~/lamplight, linked to faithtech/lamplight

1 thing needs your attention (above).
To send this report to your event manager, type /help-me
inside Creator, or press Get help on your team page.
```

**`creator uninstall` (INS-07)**

```text
This removes PathCreators from this computer:
  • your PathCreators sign-in and access key
  • the FaithTech plugin, skill and design connection
It keeps Claude Code and your code in ~/lamplight.
Remove PathCreators? [y/N]
```

### 4.3 Inside the Claude Code session (plugin voice, CRT-05)

**Banner (CRT-01):** team, time left, AI budget, a one-line purpose prompt, and the attribution.

```text
╭─ PathCreators · Creator ─────────────────────────────╮
│ Team Lamplight · 2 h 50 m left · AI budget 34% used  │
│ "Thought → Build."  What are we making today?        │
╰───────────────────────────── runs Claude Code ─╯
```

**The pair-builder's habits** (output style and skill; they adjust with the builder's level from intake):

- **Ask about purpose first**, once per idea: "Before we write code: who is this for, and why does it matter to them?"
- **Say what it's about to do** in one line before changing files: "I'll create the home screen with a list of prayer requests. OK?"
- **Explain in plain words** after each step, for new builders: "I added a form. When someone presses Send, their request is saved to your database."
- **Celebrate small wins briefly**, then point to the next step: "That works. Next, let's let people mark a request as prayed for."
- **Hand back control**: never push, publish or delete without asking.
- **Use the Create Cycle naturally** when it helps: in Lament, listen to the pain behind the idea; in Build, prototype and pause; in Steward, ask who is responsible after tonight.
- For experienced builders (Daniel): skip the explanations, stay terse, keep the purpose prompt.

| Do | Don't |
| --- | --- |
| "Your app is live at lamplight.beirut.apps… Want to share it with your team?" | "Deployment pipeline completed successfully with exit code 0." |
| "That didn't work: the database isn't connected yet. I can connect it now. Shall I?" | "Error: relation 'requests' does not exist" (with nothing else) |

---

## 5. Mechanics

| Topic | Rule | Pathfinder precedent |
| --- | --- | --- |
| Case | Sentence case for headings, buttons, labels. Proper nouns as in §3. No ALL CAPS, except short eyebrow labels if the design uses them. | "Welcome back", "Send reset link" |
| Buttons | Verb first, 1 to 3 words, saying what happens: **Create repository**, **Resend invite**, **Install Creator**. Not "OK", "Submit" or "Click here". | "Continue Module {{n}}", "Return to Dashboard" |
| Links | The link text says where it goes ("See what Creator installs"), never "here". | |
| Contractions | Yes (you're, we'll, can't). They sound human. | "Don't have an account?", "You're all set!" |
| Spelling | US English in UI copy, as Pathfinder's UI does ("program", "color"). | "Follow this program…" |
| Numbers | Numerals ("3 builders", "2 of 4"). Time left as "2 h 50 m". Clock times in the event's local time, with am/pm ("6:30 pm"). | "Step {{n}} of {{total}}", "Module {{n}} of {{total}}" |
| Progress | Use "…" (the single-character ellipsis) for ongoing actions: "Saving…", "Creating your repository…". | "Checking your reset link…" |
| Emoji | None in UI or CLI. Symbols ✓ ! ✕ carry status, always with words. | none in Pathfinder UI |
| Names | Use people's first names where we know them: "Daniel hasn't accepted…". | "{{team}} is now attached to {{event}}." |
| Faith language | In welcome, purpose and closing moments; never in errors or settings. | Tagline vs. plain form labels |

---

## 6. Accessible and translatable copy

- **Pathfinder ships in 4 languages** (English, Português, Français, Türkçe). Write every string so it can be translated: whole sentences in one key (never glued together from pieces), placeholders with names (`{{team}}`), and plurals through i18next `_one` / `_other` keys as Pathfinder does (`members_one: "{{count}} member"`). Leave about 30% room for longer translations. Avoid idioms ("crushed it", "piece of cake").
- **Don't rely on colour or symbols alone.** ✓/!/✕ always come with words; status badges carry text.
- **Alt text** describes purpose: "FaithTech community members building together at an event", not "image1.jpg". Decorative images get empty alt text.
- **Form errors** sit next to the field, are announced to screen readers (`aria-live`), and the summary says how many fields need attention.
- **Time limits:** warn early that the event is closing (at 30 and 10 minutes) on the team page and in the status line, so nobody loses work.
- **Reading level:** keep a new builder in mind. If a paragraph needs a glossary, rewrite it.

---

## 7. Copy review checklist

Before merging any user-facing text:

- [ ] Would Maya understand it on her first evening?
- [ ] Does a tool explanation say **what it is, why, and what to do now**?
- [ ] Do errors say **what happened, why (if useful) and what to do next**, without blame, raw codes or secrets?
- [ ] Is there exactly **one** clear next action?
- [ ] Buttons verb-first; links say where they go?
- [ ] Words from the "avoid" list (§3) replaced?
- [ ] Faith language only where it fits naturally (welcome, purpose, closing)?
- [ ] "runs Claude Code" present wherever Creator is branded?
- [ ] Strings translatable (no concatenation, named placeholders, plural keys)?
- [ ] CLI lines are 80 columns or fewer, commands on their own line, status not shown by colour alone?
