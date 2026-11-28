# Engineering conventions

How we branch, commit, open pull requests, review and handle secrets in the PathCreators monorepo. Many developers and AI agents work here in parallel, so these rules are strict on purpose: they keep `main` green and stop people overwriting each other.

The plan is the source of truth for *what* to build. This page covers *how* to land it. Where the plan already says something, we link to it rather than repeat it.

## Branching

- **`main` is always releasable.** Nobody pushes to it directly. Everything lands through the merge queue.
- **One branch per story:** `story/<story-id>-<slug>`, for example `story/E06.S2-claude-through-gateway`. The slug is a few lowercase words from the story title.
- **One worktree per agent.** Each agent works in its own `git worktree` on its story branch. Two agents never share a branch.
- **Short-lived fix branches:** `fix/<slug>` for small fixes that are not part of a story (a broken link, a flaky test). Keep them to a day or less.
- **Rebase, never merge.** Bring your branch up to date with `git rebase main`. Never merge `main` into a story branch; it makes the squash and the review harder.
- **A story lands as one squash commit** titled `feat(<story-id>): <story title>`, for example `feat(E06.S2): Claude Code works through PathCreators`. The merge queue steps are in [handover-executor.md §6.3](../plan/handover-executor.md#63-merge-queue-one-story-at-a-time).

## Commits

We use [Conventional Commits](https://www.conventionalcommits.org/).

```
<type>(<scope>): <subject>

<body: why, not what>

Co-Authored-By: <agent model name> <agent email>
```

**Types:** `feat`, `fix`, `chore`, `docs`, `refactor`, `test`, `build`, `ci`, `perf`.

**Scopes:** an area (`backend`, `frontend`, `cli`, `infra`, `docs`, `secrets`, `plan`) or a story id (`E06.S2`). Pick the narrowest one that fits.

Rules:

- **Subject in the imperative**, 72 characters or fewer, no full stop: `fix(cli): retry device login on timeout`, not `Fixed the login bug.`
- **Small commits.** One logical change each. A reviewer should be able to read any commit on its own.
- **The body explains why.** The diff already shows what changed. Say what problem it solves or which requirement it meets.
- **AI-agent commits end with a `Co-Authored-By:` trailer** naming the agent's model, for example `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Never commit generated build output, local config or anything from `.secrets/`.

## Pull requests

Open one pull request per story branch. The [PR template](../../.github/pull_request_template.md) asks for everything below; fill in every section or write "n/a".

- **Story and requirements.** Link the story in its epic file and list the requirement IDs it covers (for example `GW-06`, `NFR-01`).
- **Acceptance criteria.** Copy each criterion from the story and say how it is met: a test name, a screen, a command.
- **Demo steps.** Numbered steps a reviewer can follow on a fresh checkout.
- **Test evidence.** What you added, and the output of `just lint` and `just test`.
- **Zones touched.** The zones from [zones.md](../plan/zones.md) your change writes. They must match the story's declared zones.
- **Migrations.** Name any new Alembic migration. After every rebase, re-point its `down_revision` to the current head.
- **New secrets.** Name any new secret and confirm its entry is in `config/secrets.manifest.yaml`. Never include the value.
- **Screenshots** for any UI change, at desktop and mobile width.
- **Decisions on defaults.** If an open decision (`D-xx`) blocked you and you used the default from [implementation-plan §12](../plan/implementation-plan.md#12-open-decisions-that-gate-stories), say so.

Keep pull requests to one story. If you find unrelated work, open a `fix/` branch or tell the orchestrator.

## Review

**A human reviews every pull request before it merges.** No self-merge. Agents never merge, approve or tick plan status; the orchestrator does that after review.

Reviewer checklist:

- [ ] Tests are added for the new behaviour and are green in CI.
- [ ] `just lint`, `just test` and `just check-secrets` pass.
- [ ] gitleaks is clean.
- [ ] No secret values anywhere: code, tests, fixtures, logs, screenshots or the PR text.
- [ ] The change stays inside the story's declared zones and its own feature folders.
- [ ] New routers, routes, sections, panels, CLI steps or checks use the [extension points](./extension-points.md). No central list was edited to register them.
- [ ] There is exactly one Alembic head.
- [ ] The OpenAPI TypeScript client (`frontend/src/api/generated/`) was regenerated, not edited by hand.
- [ ] Lockfile conflicts were resolved under the dependency-files protocol: keep `main`'s lockfile, re-add the dependency, re-lock.
- [ ] Docs, and an ADR where needed, are updated if behaviour or a decision changed.
- [ ] User-facing copy is plain and beginner-friendly (NFR-08): no jargon, clear next steps, helpful error messages.

Leave review comments on the pull request, not in side channels, so the next agent can read them.

## Secrets

The full rules are in [implementation-plan §6](../plan/implementation-plan.md#6-secrets-management). Day to day:

- **One file per secret in `.secrets/`.** The folder is git-ignored. The file name is the setting name (for example `.secrets/session_secret`).
- **Every secret name is listed in `config/secrets.manifest.yaml`**, with its purpose, environments and owner. The manifest never holds values. Entries are append-only; on a merge conflict, keep both.
- **`just init-secrets`** writes local, development-only values for the secrets that can be generated. Real third-party keys still have to be added by hand.
- **`just check-secrets`** checks `.secrets/` against the manifest and reports anything missing.
- **`just install-hooks`** installs the gitleaks pre-commit hook. Run it once per clone; worktrees of the same clone share it.
- **Never paste a secret value** into a chat message, issue, pull request, commit message, log line or test fixture. Refer to it by name. If you think a value has leaked, stop and tell a human; rotating it is their call.

## Parallel work

The full protocol (claims, zones, merge queue, recovery) is in [dependencies.md](../plan/dependencies.md). Zones are registered in [zones.md](../plan/zones.md). The short version for agents:

- **Stay in your lane.** Write only your story's own feature folders, its declared zones, and append-only shared files under their protocol (`db-migrations`, `api-client`, `dependency-files`, `secrets-manifest`).
- **Need an undeclared zone? Stop and ask the orchestrator.** Do not edit it "just a little".
- **Never edit the plan.** `docs/plan/epics/**`, `docs/plan/index.md` and `docs/plan/dependencies.*` belong to the orchestrator.
- **Add, don't edit.** Register new work through an extension point as a new file. The extension points are auto-registered API routers, frontend routes, team-page sections, console panels, CLI commands, setup steps, doctor checks and per-module settings. See [extension-points.md](./extension-points.md).
- **Depend on contracts, not on unmerged code.** If you need something from a story that has not merged, report the missing dependency. Do not build against another branch.

To get a working local stack, see [local-development.md](./local-development.md).

## Architecture decision records

Write an ADR when:

- you want to change a choice in [implementation-plan §3.2](../plan/implementation-plan.md#32-decided-in-this-plan);
- you make any vendor, hosting or architecture decision that someone could reasonably question later;
- a spike in E02 concludes. ADR-001 to ADR-009 are already planned there.

ADRs live in [`docs/adr/`](../adr/README.md) as `NNNN-kebab-title.md`, copied from the [template](../adr/0000-template.md). The plan writes them as `ADR-001`; that is the same record as file `0001-…`.

Status goes **Proposed**, then **Accepted** once a human agrees. To change an accepted decision, write a new ADR and mark the old one **Superseded by ADR-NNNN**. Never delete or rewrite an accepted ADR. See [docs/adr/README.md](../adr/README.md) for the full process.

## Testing

What to test at each level, and with which tools, is in [implementation-plan §10](../plan/implementation-plan.md#10-testing-strategy). A pull request without tests for new behaviour does not pass review.

## Definition of Done

Use the Definition of Ready and Done in [implementation-plan §11](../plan/implementation-plan.md#11-definition-of-ready--done). In short: merged with review, tests green, docs updated, deployed to staging and demoed. Task status is tracked as described in [implementation-plan §14](../plan/implementation-plan.md#14-how-to-track-progress), by the orchestrator only.
