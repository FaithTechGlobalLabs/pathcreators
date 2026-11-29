# The FaithTech skill (E09.S1, E09.S2)

The FaithTech skill guides a team from idea to a live app (idea → plan → design → build →
commit → deploy) in the FaithTech voice, adapting to the builder's skill level, and knows the
team repository template, its database and its deploy pipeline (SKL-01, SKL-02, SKL-04,
INS-04).

## Where it lives

| Path | What it is |
| --- | --- |
| `skill/faithtech/SKILL.md` | The skill: when to use it (frontmatter `description`), how to find where the team is, the journey, the coaching loop, the rules |
| `skill/faithtech/{idea,plan,design,build,ship}.md` | One topic file per stage, read when the team reaches it |
| `skill/faithtech/environment.md` | The template's commands and rules in short, pointing to the team repo's own `README.md` / `CLAUDE.md` for detail |
| `skill/faithtech/troubleshooting.md` | Each deploy failure message from `deploy/*.sh` and `app/migrate.py`, with what to do |
| `skill/faithtech/OUTLINE.md` | The pedagogy and outline for FaithTech's review. Status: pending FaithTech approval. Not shipped to Claude |
| `skill/faithtech/dry-runs/` | E09.S2: the CHANGELOG of skill revisions, two persona walkthroughs (a new builder, an experienced one) and the protocol for real dry runs with builders (`PROTOCOL.md`) |
| `skill/faithtech/REVIEW-REQUEST.md` | E09.S2: the ready-to-send content review pack for FaithTech, with the sign-off checklist |

When `templates/team-repo/` changes (commands, deploy messages, migration rules, size limits),
update `environment.md` and `troubleshooting.md` with it.
`backend/tests/unit/test_faithtech_skill_facts.py` catches the drift it can see: links and
anchors, the template paths the skill names, the messages it quotes, a set of platform facts
(port, health check, what goes into the image, limits), the migration and laptop rules in the
template's own `CLAUDE.md`, and a size budget for the files Claude reads. It reads text: it
can't tell whether advice is good, so a template change still needs a person to reread
`environment.md` and `troubleshooting.md`.

`OUTLINE.md`, `dry-runs/` and `REVIEW-REQUEST.md` are for people. They are listed once, in
`skill/faithtech/.not-for-claude`: `package.sh` leaves them out of the bundle with it, and the
facts test and the demo read the same list.

## Versions

The skill has no version of its own. `creator-plugin/package.sh` copies `skill/faithtech/` into
the plugin as `skills/faithtech/` and replaces `metadata.version: "source"` in `SKILL.md` with
the plugin's version. The event pin (`PATHCREATORS_CREATOR_PLUGIN_EVENT_PINS`, see
[creator.md](./creator.md#packaging-versions-and-pinning-crt-06)) therefore pins the skill too,
`creator setup` installs it with the plugin, and plain `claude` loads it through the enabled
`faithtech@pathcreators` plugin.

To release a change: edit the skill, bump `version` in `creator-plugin/.claude-plugin/plugin.json`,
run `creator-plugin/package.sh`, then pin the events that should get it.

The plugin is at **1.2.2**: the skill as revised after the E09.S2 walkthroughs and their
review (see `skill/faithtech/dry-runs/README.md`), without the review files in the bundle.
1.1.0 was the first version with the skill, and E06.S6 shipped 1.0.0 without it. Tests read
the version from `plugin.json`; never hard-code it.

## Approval and dry runs (E09.S2)

Under ADR-011 nobody could be contacted during the build, so E09.S2 did what it could locally:

- **Dry runs, written, not with people:** two structured persona walkthroughs of the skill end
  to end, each with a failed deploy, a failed migration and an "I'm stuck" moment, in
  `skill/faithtech/dry-runs/`. They stand in for real dry runs; they don't replace them. Their
  31 findings, and the fixes from the story's review, are in the CHANGELOG there (plugin
  1.2.2). Four of the template behaviours they rely on were checked by running a copy of the
  template; the rest were checked by reading it.
- **Go-live:** real dry runs with one new and one experienced builder, run with
  `skill/faithtech/dry-runs/PROTOCOL.md`; FaithTech's sign-off, by sending
  `skill/faithtech/REVIEW-REQUEST.md`. Until then `OUTLINE.md` says "pending FaithTech
  approval".

**Repair.** When Creator installs a bundle it writes a receipt beside the marketplace manifest
(`plugins/.claude-plugin/faithtech-installed.json`: the bundle's SHA-256 and every file's). The
`faithtech-plugin` setup step reinstalls not only when the version differs, but also when the
installed plugin isn't exactly the event's bundle: a different checksum (a rebuilt bundle at the
same version), a missing, changed or extra file (say, the skill deleted), or no receipt (an
install by an older Creator, such as E06.S6's 1.0.0 without the skill). So `creator setup`, or
`creator setup --repair`, really repairs it.

`creator doctor` has a `faithtech-skill` check (`cli/internal/doctor/checks/faithtech_skill.go`):
the skill is in Creator's copy of the plugin, its frontmatter names and describes it, its version
is the plugin's (so it came from the same package), that version is the one the event pins (or
newer), and Claude may read its topic files without asking. Its fix is
`creator setup --repair`.

## The demo

`backend/tests/db/test_faithtech_skill_demo.py`, end to end with the production code paths as
processes (API, gateway, the built `creator`, the installed `claude`); only the model is fake
(`backend/tests/fakes/skill_upstream.py`, scripted), and the team's GitHub is the fake GitHub
(git over HTTP on a free port).

| Step | What it shows |
| --- | --- |
| Package | `package.sh` builds the plugin with the skill, then a newer bundle, so the channel's default isn't the event's pin |
| Setup | `creator setup` installs the pinned version with the skill stamped at that version, enables it for plain `claude`, and adds the read rule(s). Creator's folder is reached through a symlink, so both spellings of the folder are allowed |
| Doctor | `faithtech-skill` is ok at tonight's version. With the skill deleted it warns and points at `creator setup --repair`, which reinstalls it |
| Where do I start | Through `creator` and plain `claude`, "I have an idea, where do I start?": the skill is listed, its description is in the first request, `SKILL.md` reaches the model when it calls `Skill`, and `idea.md` loads with no permission prompt |
| A live change | "...change the heading... and put it live": the model calls `Skill`, reads and edits `app/page.html`, runs `git add`, `git commit` and `git push origin main` (allowed with `--allowedTools`, standing in for the builder's yes). The commit is on `main` of the fake GitHub repo, by Maya, with exactly that one-line change; a fresh clone of what was pushed, run with `python -m app.main`, shows the new heading |
| Uninstall | removes the read rule with the rest of Creator's settings |

Not covered: the deploy itself. The template's deploy workflow (`.github/workflows/deploy.yml`
through `tests/fakes/actions/runner.py`) needs Docker builds and the k3d staging cluster; it is
proven by `backend/tests/db/deploy/test_push_to_live.py`. This demo stops at a successful push to
the team's remote, which is what triggers that workflow on GitHub.

`backend/tests/unit/test_faithtech_skill_trigger.py` is an unscripted sanity check: a
deterministic keyword-matching "model" that sees only the skills' descriptions and the builder's
prompt must pick the FaithTech skill for builders' usual words ("where do I start", "what next",
"put my app live", "my deploy failed") and `team-status` for "how much AI budget is left".

```
cd backend && uv run pytest tests/db/test_faithtech_skill_demo.py tests/unit/test_faithtech_skill_trigger.py tests/unit/test_faithtech_skill_facts.py -v -s
```

## Reading topic files

Claude Code asks before it reads a file outside the project, and the plugin lives in Creator's
folder. So Creator's `faithtech-plugin` setup step also adds one rule to `permissions.allow` in
Claude Code's user settings, for exactly the installed plugin's skills folder:

```json
"permissions": { "allow": ["Read(/<Creator's folder>/plugins/faithtech/skills/**)"] }
```

(On Windows the path is written in Claude Code's POSIX form: `Read(//c/Users/…/skills/**)`.)
If symlinks make the folder's real path different (on macOS, `/var` is `/private/var`), the step
adds a second rule for the real path: Claude Code 2.1.332 matches a read against the path as it
sees it (the marketplace path), so the real path alone isn't enough. The step records which
rules it added. Undo and `creator uninstall` remove only those entries, and the `permissions` object or `allow` list only if setup created them and they are
now empty, so the builder's own rules stay. `creator doctor`'s `faithtech-skill` check warns if
the rule is missing. A plugin's own `settings.json` can't carry the rule, and `allowed-tools`
in `SKILL.md` would make the skill itself need approval, which is why it lives in the setup step.

If the rule is missing anyway, Claude asks the builder before reading a topic file, and in
print mode the read is refused; the skill then carries on from `SKILL.md`.
