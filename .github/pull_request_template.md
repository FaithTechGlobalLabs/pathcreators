<!--
Title: for a story, use `feat(<story-id>): <story title>`, e.g. `feat(E06.S2): Claude Code works through PathCreators`.
For other changes, use a Conventional Commit subject, e.g. `fix(cli): retry device login on timeout`.
Conventions: docs/engineering/conventions.md
Fill in every section. Write "n/a" where a section does not apply. Never paste a secret value anywhere in this PR.
-->

## Story

<!-- Link the story in its epic file, e.g. docs/plan/epics/E06-build-with-claude.md, and give the branch name. -->

- Story:
- Requirement IDs:
- Open decisions (D-xx) where the default was used:

## What changed and why

<!-- A few sentences. Focus on why; the diff shows what. -->

## Acceptance criteria

<!-- Copy each criterion from the story. Say how it is met: a test name, a screen, a command. -->

- [ ] Criterion: ... How it is met: ...
- [ ] Criterion: ... How it is met: ...

## Demo steps

<!-- Numbered steps a reviewer can follow on a fresh checkout. -->

1.
2.

## Test evidence

<!-- Tests added, and a short excerpt of the output. -->

- [ ] `just lint` passes
- [ ] `just test` passes
- [ ] `just check-secrets` passes
- [ ] gitleaks is clean

## Zones touched

<!-- List the zones from docs/plan/zones.md this PR writes. They must match the story's declared zones. -->

- Zones:
- [ ] Only the story's own feature folders and declared zones are written
- [ ] New routers, routes, sections, panels, CLI steps or checks use the extension points (no central list edited)

## Shared files

- [ ] Migration: none / `<revision>`, `down_revision` re-pointed to the current head after rebase, one Alembic head
- [ ] OpenAPI client regenerated (not hand-edited), or no API change
- [ ] Lockfiles re-locked from `main`'s version, or no dependency change

## Secrets

<!-- Names only. Never values. -->

- [ ] No new secret, or new secret `<name>` added to `config/secrets.manifest.yaml`
- [ ] No secret values in code, tests, fixtures, logs, screenshots or this PR

## Docs

- [ ] Docs updated where behaviour changed
- [ ] ADR added or updated if a decision changed (docs/adr/)
- [ ] User-facing copy is plain and beginner-friendly (NFR-08)

## Screenshots

<!-- Required for UI changes: desktop and mobile width. Delete this section otherwise. -->

## Notes for the reviewer

<!-- Anything risky, unfinished or worth a closer look. AI-authored PRs: name the agent's model. -->

<!-- Reminder: a human must review before merge. Authors and agents never merge their own PR. -->
