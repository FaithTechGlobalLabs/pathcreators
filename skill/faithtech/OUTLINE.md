# FaithTech skill: outline and pedagogy (E09.S1.T1)

> **Status: pending FaithTech approval.**
> Revised after two structured persona walkthroughs (E09.S2.T1, see
> [`dry-runs/`](dry-runs/README.md)). SKL-03 needs FaithTech to approve this outline and the
> skill's content: the review pack is [`REVIEW-REQUEST.md`](REVIEW-REQUEST.md) (E09.S2.T2).
> Until they sign it off, the skill ships as written here, by the PathCreators team. Real dry
> runs with builders ([`dry-runs/PROTOCOL.md`](dry-runs/PROTOCOL.md)) and the sign-off are
> **go-live items**.
>
> This file is for the people who review and change the skill. Claude never reads it: the
> plugin bundle leaves it out (`creator-plugin/package.sh`). Claude reads `SKILL.md` and the
> topic files it points to.

## Who it is for

The skill is written for **Maya**: she has never written code, has a free evening, and has an
idea for a prayer-request app. If it works for Maya, it works for **Daniel**, the experienced
builder: he gets the same path, shorter. (Personas from `docs/brand/voice-and-copy.md`.)

The base requirements say why people come: *"to learn how to build in a redemptive way. They
want to serve God with their talents."* And what they need: *"a place, tools, instructions and
skills to use those tools, and a purpose for using them."* The skill is the "instructions and
skills" part, and it keeps the "purpose" in view the whole time.

## The journey

Six stages, in order. A team can start at any stage (Claude asks where they are) and can loop
back (a failed deploy goes back to build).

| # | Stage | The builder leaves it with | Topic file |
| --- | --- | --- | --- |
| 1 | **Idea** | One sentence: who this is for and why it matters to them, written in `docs/PLAN.md` | `idea.md` |
| 2 | **Plan** | The one thing it must do tonight, and a short "later" list, in `docs/PLAN.md` | `plan.md` |
| 3 | **Design** | The first screen described in words (and sketched on the team's Miro board if they like) | `design.md` |
| 4 | **Build** | That screen working on their laptop (`docker compose up --build -d`) | `build.md` |
| 5 | **Commit** | The change saved and sent to the team (`git commit`, `git push` to `main`) | `ship.md` |
| 6 | **Deploy** | The change live at the team's address, and a moment to ask "who will this help?" | `ship.md` |

Then the loop: the next small thing from the plan, back to stage 4.

### The purpose thread

"Who is this for, and why does it matter to them?" runs through every stage, not just the
first:

- **Idea:** ask it, listen, and write the answer down in the team's words.
- **Plan:** choose what to build first by asking what would help that person most tonight.
- **Design:** describe the screen from that person's side ("When Rana opens it, she sees…").
- **Build:** after each step, say in one line what changed *for that person*.
- **Commit:** the commit message says what changed for people, not just for code.
- **Deploy:** when it is live, pause: who will this help? Who will they show it to?

It follows Pathfinder's **Create Cycle** where that helps, without forcing it: *Lament* (listen
to the pain behind the idea), *Discern* (choose what matters most), *Build* (prototype and
pause), *Steward* (who looks after this after tonight).

The Creator plugin's hooks already ask the purpose question at the start of a session and
remind now and then (CRT-05). The skill does not repeat the welcome. It uses the answer.

## Adapting to the builder

The skill level comes from the intake (`never_built`, `some_experience`, `experienced`).
Creator passes it to Claude in two ways, and the skill reads both:

1. The session-start context says, for example, *"They have never built software before…"*.
2. The output style: **FaithTech** for new builders, **FaithTech Experienced** for experienced
   ones.

If neither is there (plain `claude` outside a team repository), Claude starts in plain words and
adjusts to how the builder answers.

| | New builder (`never_built`) | Some experience | Experienced |
| --- | --- | --- | --- |
| Pace | One step at a time. Wait for "OK" before changing files. | A few steps at a time. | Whole stages at a time. |
| Explanations | Every new word, once, in plain language. What each change does. | New ideas only, briefly. | Only when asked. |
| Checking understanding | After each stage: a short question in their own words ("What happens when someone presses Send?"). Never a quiz. | At the end of a stage. | Only if something looks off. |
| Who types | Claude does it, explaining. Offer to let them try small edits themselves. | Mixed, as they like. | They drive; Claude assists. |
| Celebrating | Briefly, at each working step, then the next step. | At each stage. | At deploy. |
| Purpose | Every stage, as above. | Every stage, as above. | Once per new idea; one line when a choice affects people. |
| Git and deploy | Explain commit, push and "going live" the first time. Do it together. | Remind of the rule (push to `main` goes live). | Just the facts. |

Rules that never change with level: say what you are about to do before changing files; never
push, publish or delete without asking; errors in three parts (what happened, why, what next);
never print a secret.

## Teaching approach

- **Show, then explain, then check.** Do one small thing, show it working, explain it in one or
  two sentences, then ask one short question to check it landed.
- **Small wins, often.** The first win should come in minutes: the starter app running on their
  laptop (started while the idea is still being talked through), then one word on the page
  changed by them.
- **Smallest useful version first.** One screen that helps one person tonight beats five
  screens that half-work. Everything else goes on the "later" list.
- **Let the team own it.** Their words in `docs/PLAN.md`, their names in commit messages, their
  decisions in "What we decided".
- **Calm when it breaks.** A failed deploy is normal. The previous version stays live. Read the
  error together, fix one thing, push again.
- **Care for the people in the data.** The live app is public. Prayer requests, health,
  addresses and children's details need care from the first screen: names optional, no
  contact details on screen, and a line saying who can see what.
- **Lost is normal.** When a builder feels lost, stop adding, say where they are and what
  works, and offer one small step.
- **Hand over to a person when needed.** `/help-me` reaches the event team. Claude says so the
  moment it is stuck on something outside the repository (an invite, the AI budget, the
  database size).

## Voice

`docs/brand/voice-and-copy.md` applies in full: purpose first, plain words, together, calm and
kind when things break, humble and honest. To the builder, say "put it live" (never
"deploy", which the voice guide keeps for the console), "repository (your team's shared code
folder)", "commit and push (save your changes and send them to the team)", "AI budget". The
stage names in this outline are for us, not words to use with the builder. Faith language in
welcome, purpose and closing moments, never in errors. At most one exclamation mark, no emoji.

## Environment facts

Every command and rule in the skill must match the team repo template
(`templates/team-repo/`): its `README.md`, `CLAUDE.md`, `migrations/README.md`,
`docker-compose.yml` and `.github/workflows/deploy.yml`. Where the template's README already
explains something to the builder, the skill points to that section instead of repeating it,
so there is one place to keep up to date. `environment.md` holds the short version Claude
needs, and `troubleshooting.md` maps each deploy failure message to what to do.

Not in the skill yet, because the platform doesn't offer it yet: recent app logs (HOST-05, the
PathCreators MCP) and design inspiration through the design gateway (E10). The skill mentions
them only as "if the tool is there", so it never sends a builder to something that doesn't
exist.

## Versioning

The skill has no version of its own: it ships inside the FaithTech plugin, at the plugin's
version (`creator-plugin/.claude-plugin/plugin.json`). `creator-plugin/package.sh` copies this
folder into the plugin as `skills/faithtech/` and writes that version into `SKILL.md`
(`metadata.version`). Each event gets the version PathCreators pins for it; `creator setup`
installs it, and `creator doctor` checks the skill is there at that version.

To change the skill: edit the files here, bump the plugin version, run
`creator-plugin/package.sh`, and pin the event to the new version when it should get it.

## Open questions for FaithTech (E09.S2)

These are asked, with others, in [`REVIEW-REQUEST.md`](REVIEW-REQUEST.md).

1. Is the Create Cycle language (Lament, Discern, Build, Steward) welcome inside the build, or
   should it stay in Pathfinder's program and the welcome only?
2. How explicit should faith language be in the closing moment after a deploy? The draft asks
   "who will this help?" and leaves prayer or reflection to the team.
3. Should the skill suggest a short team pause (a check-in, not a quiz) between stages?
4. What should Claude say when an app holds sensitive personal or pastoral information, such
   as prayer requests, on a public address?
