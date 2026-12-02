# How the PathCreators user guide is written

This is the standard every page in `docs/guide/` follows. It combines four established frameworks, each used for what it does best.

| Framework | What we take from it |
| --- | --- |
| [Diátaxis](https://diataxis.fr/) | The structure: four kinds of page that never mix. |
| Minimalism, Carroll and van der Meij ([overview](https://en.wikipedia.org/wiki/Minimalism_(technical_communication))) | Start from real tasks, keep it short, let people act at once, and help them notice and recover from errors. |
| [Google developer documentation style guide](https://developers.google.com/style/procedures) | Procedure and screenshot rules. |
| [Microsoft Writing Style Guide](https://learn.microsoft.com/en-us/style-guide/checklists/procedures-and-instructions-checklist) | Step limits, imperative verbs, UI formatting, keyboard paths, alt text. |

## 1. Who the guide is for

Each reader comes with one role and one goal. Write for that person, not for "users".

| Role | Who they are | What they want from the guide |
| --- | --- | --- |
| **Builder** | Writes code at a build night; may never have built anything | Get set up, build with Claude, ship the app, get help |
| **Team member** | On a team but not writing code (design, content, research) | Join, do the intake, follow the team, use the board and design inspiration |
| **Team leader** | Registers the team and invites people | Register, invite, track who's ready, manage the team |
| **Event organiser** (event manager) | Runs one or more events | Set up an event, approve teams, watch the night, answer help, close cleanly |
| **Admin** (FaithTech admin) | Runs the platform | Manage organisers, AI providers and prices, invite links, system status |

Everyone also needs **Getting started**: open an invite, set up an account, sign in, find their way around.

## 2. The four kinds of page (Diátaxis)

| Kind | Purpose | Shape | Folder |
| --- | --- | --- | --- |
| **Tutorial** | Learning by doing, start to finish | One guided path with a guaranteed result: "Your first build night as a builder" | `tutorials/` |
| **How-to guide** | Getting one task done | Title "How to …"; prerequisites; ≤7 numbered steps; result; if something goes wrong | `how-to/` |
| **Reference** | Looking things up | Tables and lists: screens, statuses, badges, roles and permissions, limits | `reference/` |
| **Explanation** | Understanding | Prose: how a build night works, why AI budgets, why invite links work once | `explanation/` |

Never mix them. A how-to doesn't teach background; it links to the explanation. A tutorial doesn't list every option; it links to the reference.

Each role has one tutorial and the how-tos it needs. Reference and explanation pages are shared.

## 3. Minimalism

- **Start from the task.** Every page answers "what is the reader trying to do right now?" in its first line.
- **Act at once.** The first step comes within the first screen. No preamble, no history, no marketing.
- **Cut.** If a sentence doesn't help the reader act or decide, delete it. Prefer one short sentence to two.
- **Errors are part of the task.** Every how-to ends with **If something goes wrong**: the real messages the app shows (quote them exactly), what they mean, and what to do.
- **Let the screen do the talking.** Describe what to do, not what the reader can already see.

## 4. Procedures

- Introduce each procedure with one sentence that adds context beyond the heading (Google).
- Use numbered steps for sequences and bullets for options. At most **7 steps** (Microsoft); split longer tasks.
- **One action per step**, imperative verb first: "Select **Approve**." Menu paths combine with ">": "Select **Manage** > **Change AI quota**."
- Put the location before the action: "In the sidebar, select **Console**."
- **Bold** exactly the label the reader clicks or types into, spelled as on screen. `Code` for anything typed into a terminal, and for URLs and file names.
- Use "select" for clicking or tapping (works on any device). Don't use "click here".
- Give the keyboard path when it isn't obvious (e.g. the 6-digit code boxes accept paste).
- End with the result: "The team moves to **Approved** and its members get an email."
- Prerequisites go in a short **Before you start** list, never inside a step.

## 5. Screenshots and images

- **Sparingly.** Add a screenshot when it shows something words can't, or to confirm the reader is in the right place. At most one per 2–3 steps.
- **Crop to the area that matters** (Google). Full-page shots only in tutorials and the screen reference.
- **Highlight the target.** Draw a 2px outline in the brand focus colour, plus a small numbered badge matching the step number, around the element the step refers to. Never cover the label.
- **Consistency.** Desktop shots at 1440×900 in the **light** theme; phone shots at 390×844 in the **dark** theme, used only where the phone flow differs or matters (approving teams, the intake, the team page). Same seeded demo data everywhere.
- **No real personal data.** Only the seeded demo accounts (`@example.org`) and demo events. Never a real email, name or token. Blur nothing: if a secret would show, don't take that shot.
- **Introduce each image** with a sentence, unless it immediately follows the step that shows it.
- **Alt text** says what the image shows and why it matters, in under 150 characters, without "Image of …". Example: `The event page on a phone, with Approve and Reject under each waiting team.`
- File names: `images/<role>/<page-slug>-<n>.png`, lowercase, hyphens. PNG, at most ~300 KB (crop and compress).

## 6. Words

- Plain, kind and direct, like the app itself. Second person ("you"), present tense, active voice.
- Use the app's own words for things (**team page**, **intake**, **AI budget**, **Creator**, **console**, **invite link**). Define each in the glossary on first use, and link it.
- Sentence-case headings that say what the section does: "Approve a team", not "Team approval".
- Short paragraphs (≤3 sentences). Lists over long sentences.
- No "simply", "just", "easy" or "obviously".
- Numbers as digits; times in 24-hour format, as the app shows them.

## 7. Page template (how-to)

```markdown
# How to <do the task>

<One sentence: when and why you'd do this.>

**Who can do this:** <role(s)>

## Before you start
- <prerequisite>

## Steps
1. In the sidebar, select **…**.
2. …

![<alt text>](../images/<role>/<slug>-1.png)

**Result:** <what the reader sees now and what happens next>.

## If something goes wrong
| You see | What it means | What to do |
| --- | --- | --- |
| "<exact message>" | … | … |

## Related
- <links to tutorial / reference / explanation>
```

## 8. Review checklist

- [ ] The page is one Diátaxis kind only.
- [ ] The first line states the task; the first step is on the first screen.
- [ ] ≤7 steps, one action each, imperative verb first, UI labels bold and exact.
- [ ] Every label, message and path was checked against the running app.
- [ ] Screenshots cropped, highlighted, consistent, introduced, with alt text; no real personal data.
- [ ] "If something goes wrong" quotes real messages.
- [ ] Links work; glossary terms linked on first use.
