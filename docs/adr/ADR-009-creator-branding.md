# ADR-009: Creator branding through Claude Code's extension points

- **Status:** Accepted at M0 (ADR-013, 2026-11-29). All extension points are verified working. Attribution reads "runs Claude Code" (ADR-010). Accepted or not at the M0 review.
- **Date:** 2026-11-28
- **Deciders:** Product owner, FaithTech brand owner
- **Story / requirements:** E02.S1.T4 · A-8, C-13, CRT-01 … CRT-08, D-05, D-15
- **Related:** ADR-001 (upstream mix), ADR-002 (gateway; status line data), ADR-010 (owner decision: internal use)

## Context

C-13 says builders run **Creator** (`creator`). It is a FaithTech-branded terminal app that sets up the device and then launches the **official, unmodified** Claude Code with FaithTech configuration delivered through supported extension points only. A-8 asks whether that is possible in practice and within Anthropic's terms. CRT-07 requires attribution without implying Anthropic endorsement; ADR-010 fixes the wording as "runs Claude Code", not "powered by Claude Code".

## What was built and verified

- **Launcher:** `spikes/E02.S1/launcher/creator-spike` (bash). It is the spike stand-in for the Go `creator` binary. It:
  - prints a FaithTech banner ("Creator (spike) · runs Claude Code") on stderr
  - runs a pre-flight against the gateway: token helper present, gateway reachable, `/pc/status` returns team / event / budget / time left; a closed event stops with the message and a next step (CRT-02)
  - writes a **session-scoped** settings file and launches `claude --plugin-dir <plugin> --settings <file>`
  - does not touch the builder's own `~/.claude` settings
- **Plugin:** `spikes/E02.S1/launcher/faithtech-plugin/` (`.claude-plugin/plugin.json`, name `faithtech`). Each component carries an `FT-MARK-*` marker so the mock upstream's request log can show what reached the model.

All checks used Claude Code 2.1.332 against the mock gateway, with no Anthropic login.

| Extension point | What we shipped | How it was verified | Result |
| --- | --- | --- | --- |
| **Plugin** via `--plugin-dir` | `faithtech@inline` v0.0.1-spike | `init` event lists it under `plugins` | ✅ |
| **Skill** | `skills/pathcreators-guide/SKILL.md` | Listed as `faithtech:pathcreators-guide`. Its description (`FT-MARK-SKILL`) is in every model request. Invoking it (`/pathcreators-guide` or `/faithtech:pathcreators-guide`) loads the body (`FT-MARK-SKILL-BODY`). | ✅ |
| **Slash command** | `commands/status.md` runs `!pc-status` from the plugin's `bin/` (on PATH while the plugin is enabled) | `/faithtech:status` injected `FT-MARK-COMMAND` and the **live gateway JSON** (team, budget %, seconds left) into the prompt | ✅ |
| **Output style** | `output-styles/faithtech.md` (`keep-coding-instructions: true`), selected with `"outputStyle": "faithtech:FaithTech"` | `init.output_style = faithtech:FaithTech`. `FT-MARK-OUTPUT-STYLE` is in the system prompt sent upstream. | ✅ |
| **SessionStart hook** | `hooks/hooks.json` → `session-start.sh`, which prints `additionalContext` | `hook_started` / `hook_response` events. `FT-MARK-SESSION-HOOK` is in the model context. | ✅ |
| **Status line** (settings, not a plugin component) | `statusLine.command = launcher/statusline.sh`, which reads `/pc/status` with the builder token and caches it for 60 s | Interactive TUI captured in a pseudo-terminal (`scripts/tui_capture.py`). Bottom row: `FaithTech PathCreators · Team Lumen · 0% AI budget · 7h 59m left · runs Claude Code`. Interactive `/faithtech:status` also worked. | ✅ |
| **Company announcement** | `companyAnnouncements` | First launch: folded under Claude Code's own one-time notice ("1 more notice hidden"). Second launch: shown under the header ("Welcome to PathCreators! Ask: who is this for, and why does it matter?") | ✅ (from the second launch on) |
| **Spinner tips** | `spinnerTipsOverride` (a tip pointing to `/faithtech:status`) | Accepted by settings validation; not captured on screen | ⚠️ not visually verified |
| Claude Code's own header | Unchanged: Claude Code logo, "Claude Code v2.1.332", "API Usage Billing" | TUI capture | ✅ kept, as required for attribution |

### Findings that shape the design

1. **Plugin components are namespaced** (`faithtech:status`). Unique short names also resolve: `/pathcreators-guide` worked. But a name that clashes with a built-in does **not** resolve to the plugin: `/status` returned "isn't available in this environment". CRT-04 lists `/status`, which clashes with Claude Code's built-in `/status`. **Rename it to `/team-status` or `/pc-status`.** Also check `/help-me` against `/help` before building E06.
2. **Status lines are not a plugin component** (plugins reference: <https://code.claude.com/docs/en/plugins-reference>). Creator delivers the status line through `--settings` (session scope). For CRT-08 ("plain `claude` still works"), `creator setup` would write it to the user settings instead, with consent.
3. **`!command` in a plugin command fails the permission check** when the command contains shell variables ("A variable in this command can't be checked before it runs"). Put such logic in a script under the plugin's `bin/` and call it by bare name. That works.
4. `--plugin-dir` is session-only. For pinned per-event versions (CRT-06) and for plain `claude` (CRT-08), distribute the plugin from a FaithTech **plugin marketplace**, with the version pinned per event. Creator can keep using `--plugin-dir` against its own downloaded, version-checked copy.
5. In 2.1.332, the default permission mode is **auto**: a classifier reviews tool calls and makes extra model requests through the gateway. Decide in E06 whether Creator sets a different `permissions.defaultMode` for beginners, and budget the extra calls (ADR-002).

## Terms and attribution check (public docs, read 2026-11-28)

**Scope (ADR-010).** PathCreators is internal: Creator is used by the owner's own people and is not distributed, sold or offered as a product. So the rules about offering Claude Code *in your products* to outside customers are not the frame here. The rules below still apply because they govern how Claude Code itself may be run and named, whoever runs it. The Anthropic passage about paying for other people's usage, and its carve-out for a customer's own authorised users, is quoted once in [ADR-010](ADR-010-internal-use-upstreams-and-accounts.md#context) and not repeated here.

| Rule (source) | Creator design | Status |
| --- | --- | --- |
| "**The Claude Code binary must not be modified.** Claude Code must be installed and run as published by Anthropic" (<https://code.claude.com/docs/en/legal-and-compliance>) | Creator `exec`s the official `claude` from its official channel. No patching, no wrapping of the TUI. Configuration only through plugin and settings. | ✅ meets |
| Never "remove, disable, or restrict any authentication method built into it (including methods that permit signing in with a Claude account or the user's own API key)" (same page) | Creator passes session-scoped settings only. It must **not** use managed settings to lock providers (`allowedProviders`, `forceLoginMethod`). `/login` stays available, and a builder may use their own account. ADR-010 keeps this rule. | ✅ meets, **if** E06 keeps managed lock-down out of Creator |
| Plain-text attribution: you can say your product "runs Claude Code" or "has Claude Code preinstalled", but not use the Claude Code or Anthropic names or logos in your own product name or logo, or suggest Anthropic built or endorses it (same page) | Product name "Creator" / "FaithTech PathCreators". No Anthropic or Claude logos. Banner and status line say **"runs Claude Code"**, never "powered by Claude Code" (ADR-010). | ✅ meets |
| Agent SDK branding guidance: no "Claude Code"-branded ASCII art or visuals that mimic Claude Code (<https://code.claude.com/docs/en/agent-sdk/overview#branding-guidelines>) | Written for Agent SDK products, but its spirit applies. Creator's banner uses FaithTech art, not Claude Code's look or mascot. Claude Code's own header stays visible. | ✅ meets; keep the banner visually distinct |
| Trademark Guidelines: no use that implies Anthropic's sponsorship or endorsement; other uses need prior written approval (<https://www.anthropic.com/legal/trademark-guidelines>) | No logos. No "official", "partner" or "certified" wording. | ✅ meets; any logo use needs written permission |
| Claude Code use is "subject to Anthropic's Commercial Terms of Service" (<https://github.com/anthropics/claude-code/blob/main/LICENSE.md>) | The owner's organisation uses Claude Code under the Commercial Terms with its own Console org (ADR-001). Internal use for its own authorised users (ADR-010). | ✅ owner decision (ADR-010), accepted risk recorded there |
| Usage Policy applies to all users (<https://www.anthropic.com/legal/aup>) | Builders accept a PathCreators acceptable-use notice that includes Anthropic's Usage Policy. | To do in E05/E06 |

**Open points:** none blocks M0. Whether the launcher plus plugin, output style, hooks and status line counts as "running Claude Code as published" and not a modification can optionally go into the Anthropic email (ADR-001, optional questions).

## Decision drivers

- Brand FaithTech's experience without forking or patching Claude Code (C-13, licence).
- Automatic Claude Code updates keep working (CRT-06).
- Plain `claude` remains usable (CRT-08).
- Attribution is honest and compliant (CRT-07): "runs Claude Code".

## Options considered

1. **Wrapper + plugin + settings** (this spike): a launcher plus plugin (skills, commands, hooks, output style, `bin/`), with the status line and announcements in settings.
2. **Wrap or overlay the TUI** (a pty proxy that redraws, or a custom renderer). Rejected: fragile, and arguably "modifying" the experience.
3. **Agent SDK-based custom CLI** (a FaithTech agent "Powered by Claude"). It would not be Claude Code, would lose Claude Code's tooling, and would be a much bigger build. Rejected for v1.
4. **Fork Claude Code.** Not possible: licence and terms.

## Decision (proposed)

Adopt **option 1**. Creator (Go, implementation plan §3.2):

- Prints its own FaithTech banner and runs the pre-flight (CRT-01/02).
- Then `exec`s the official `claude` with `--plugin-dir <pinned plugin>` and `--settings <session settings>`: `apiKeyHelper` = `creator token`, `statusLine` = `creator statusline`, `outputStyle` = `faithtech:FaithTech`, announcements, spinner tips.
- `creator setup` can write the same into user settings, with consent, for CRT-08.
- The FaithTech plugin ships skills, commands (renamed so none clashes with built-ins), SessionStart and other hooks, output styles and `bin/` helpers. It is distributed from a FaithTech marketplace and pinned per event.
- Attribution reads **"runs Claude Code"** in the banner and status line, never "powered by Claude Code" (ADR-010). Claude Code's own header is never hidden.
- Creator never uses managed settings to restrict authentication methods.

## Consequences

- No fork and no update burden: Claude Code updates through its own channel. Our surface is the documented plugin and settings schema. A Claude Code release that changes these must be caught by a Creator smoke test, which can reuse `spikes/E02.S1/launcher` plus the `FT-MARK` checks.
- The status line needs its own small authenticated endpoint (`/pc/status` in the spike), cached ≤ 1 request/min (CRT-03).
- The CRT-04 command names change (`/status` clashes with a built-in), and the CRT-07 wording becomes "runs Claude Code". Both are requirement edits for the orchestrator (requirements-v2 belongs to E02.S5).

## Evidence

- Launcher and plugin: `spikes/E02.S1/launcher/`
- Verification runs: README §"T4 branding". Mock request log entries carry the `FT-MARK-*` markers.
- TUI capture: `spikes/E02.S1/evidence/t4-tui.screen.txt`
- Docs (read 2026-11-28):
  - <https://code.claude.com/docs/en/plugins-reference>
  - <https://code.claude.com/docs/en/output-styles>
  - <https://code.claude.com/docs/en/statusline>
  - <https://code.claude.com/docs/en/hooks>
  - <https://code.claude.com/docs/en/settings-reference> (`companyAnnouncements`, `spinnerTipsOverride`, `statusLine`, `outputStyle`)
  - <https://code.claude.com/docs/en/legal-and-compliance>
  - <https://code.claude.com/docs/en/agent-sdk/overview>
  - <https://www.anthropic.com/legal/trademark-guidelines>
