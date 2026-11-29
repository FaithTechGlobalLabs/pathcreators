# PathCreators delivery status

**Updated:** 2026-11-28, session 1 (Sprint 0) · **Machine:** bosh (Linux) · **Remote:** local bare repo `/home/bisharah/ITC/faithtech/pc-remote.git` (stand-in for H1, [ADR-011](../adr/ADR-011-autonomous-local-first-delivery.md))

> **Mode: full autonomy ([ADR-011](../adr/ADR-011-autonomous-local-first-delivery.md)).** The orchestrator decides everything, including M0, reviews every story with a fresh subagent, and is the merge queue. Missing inputs get local stand-ins. A task is `[x]` only when its acceptance criteria are verified locally. Going live is listed in [`go-live.md`](./go-live.md).
>
> **Hard limits:** no spending, no paid cloud resources, no contacting vendors or people, no publishing.

## Owner decisions in force

- [ADR-010](../adr/ADR-010-internal-use-upstreams-and-accounts.md): PathCreators is internal only.
  - Upstreams are an Anthropic API key pool plus other LLM server providers. Subscription seats are removed.
  - The shared Mobbin account is approved.
  - PathCreators has its own sign-in ([ADR-006](../adr/ADR-006-own-sign-in.md)).
- [ADR-011](../adr/ADR-011-autonomous-local-first-delivery.md): full autonomy, local-first delivery.

## Progress

See [`../plan/index.md`](../plan/index.md) for the live numbers.

**Merged:**

| Story | Commit | Review findings fixed before merge |
| --- | --- | --- |
| E03.S1 Brand discovery | `aba31c5` | 13 fixed:<br>• light-mode contrast in recipes<br>• added the shadcn `tokens.css` mapping<br>• alpha compositing in the contrast checker<br>• blurred people and cropped the staff grid<br>• open fonts for the lockups<br>• DRAFT markers<br>• pinned tooling |
| E02.S4 Sign-in, Miro, signing | `bd10c8b` | ADR-006 rewritten for own sign-in. Pathfinder internals trimmed. ADR-007 uses our own Miro app. Notarisation steps fixed. |
| E02.S2 Mobbin | `d8f5307` | ADR-003 accepted. Dependencies locked. Distinct rate-limit and auth errors. Real leak test. Lazy client. |
| E01.S1 Local skeleton | `1e8ff81` | macOS-safe start/stop, port-override safety, nav registry, fail-loud discovery, auto-installed gitleaks hook, per-project compose volumes |
| E02.S1 Claude gateway spikes | `40a8f1b` | gzip passthrough, truncated-stream errors, reproducible mid-stream evidence, header/query pass-through, real auth-stripping test, ADRs aligned with ADR-010 |
| E03.S2 Branded shell | `d7c4f05` | offline `just test`, colour guard across features, fresh screenshots, gallery out of prod nav, FormField/Progress a11y, e2e on prod build |
| E01.S2 CI + local staging | `f8a39ca` | DNS blocker, client-IP trust, **Envoy Gateway replaces the retired ingress-nginx (ADR-012)**, control-plane firewall, DB isolation, promotion by digest |
| E04.S1 Own sign-in ⭐ | `56786e2` | proxy IP, Redis fail-closed, targeted lockout, login-CSRF notice, SMTP/env defaults, per-event managers |
| E04.S2 Events + audit ⭐ | `f8cbd18` | divide-by-zero, row lock + DB checks, safe downgrade, **least-privilege app DB role**, post-open edit rules, peak factor, event time zones |
| E02.S3 Repo + app spike | `d26504f` | scripts can't hit the shared cluster, Service-based isolation bypass blocked, ADR claims corrected, collision-free names, webhook redelivery, DB ownership |
| E02.S5 **M0: GO** | `bc1f09d` | decided by the orchestrator ([ADR-013](../adr/ADR-013-m0-go-no-go.md)); ADR-002, ADR-008 and ADR-009 accepted |

**Running (resume point, 2026-11-29 ~15:40):**

Merged since the previous resume point: E07.S3, E11.S2, E07.S5, E06.S4, E12.S1, E11.S1, E06.S7.

| Story | Worktree | State |
| --- | --- | --- |
| E06.S6 ⭐ Creator terminal | `pc-worktrees/E06.S6` | review fixes done (signing key fail-closed, downgrade, hook scope, cache identity). **Next: CI + merge.** |
| E13.S1 event close | `pc-worktrees/E13.S1` | building |
| E12.S3 alerts + token anomalies | `pc-worktrees/E12.S3` | building |
| E12.S2 console actions + audit viewer | `pc-worktrees/E12.S2` | building |
| E13.S3 spend guards | `pc-worktrees/E13.S3` | building |
| E14.S2 gateway HA + k6 | `pc-worktrees/E14.S2` | building |
| E12.S4 upstreams admin | `pc-worktrees/E12.S4` | building |
| chore: dynamic test ports | `pc-worktrees/chore-ports` | building. Fixed ports caused cross-agent CI flakes. |

Held back on purpose: E11.S3 (a11y audit). It locks every frontend zone, so it runs after E12.S2 and E13.S3. Next on the critical path after E06.S6: E09.S1 (skill), then E09.S2.

Helpers: `pc-tools/rebase_regen.sh <ID>` (rebase preferring the branch, report overlapping files, regenerate the client), then `pc-tools/ci_merge.sh <ID> <branch> "<title>"`.

## Decisions taken by the orchestrator

| Decision | Record |
| --- | --- |
| E03.S1.T2 (FaithTech approval) closed. The shell ships a plain "PathCreators" text wordmark until FaithTech approves. | go-live G-40 |
| Miro: board per team through our own app, with a per-event switch to frame-per-team | ADR-007 |
| Installer trust: checksum-verified scripted install plus a minisign-signed `SHA256SUMS`. No certificates for launch; signing stays optional in the pipeline. | `docs/vendor/code-signing.md`, go-live G-22 |
| E02.S2.T2 is done-locally against the fake Mobbin backend | go-live G-20 |
| E03.S2 depends only on E03.S1.T1 and T3. E04.S1 depends only on E02.S4.T1 and takes over the email service from E04.S3. | plan |
| E06.S2 starts before E06.S1, with task-level deps. E07.S1 depends on E04.S3, not E05.S4. | plan, 2026-11-29 |
| Ingress is Envoy Gateway, not ingress-nginx (retired 2026-03) | ADR-012 |
| A dedicated GitHub org on Free for team repos; teams create repos before the event | ADR-004 |
| **Host constraint:** only one k3d cluster fits (inotify limit, no sudo). `pc-e01s2` is the shared local staging; disposable clusters run in a VM. | AGENT_RULES |

## Next dispatch

- After E04.S3: **E05.S1** (intake), **E05.S4** ⭐ (approval) and **E07.S1** (team environments), in parallel.
- After E05.S4: **E06.S1** ⭐ (builder sign-in from the terminal), then the waiting E06.S2 tasks.

## Housekeeping

- Local ports for the `pc` stack:

  | Service | Port |
  | --- | --- |
  | Postgres | 58432 |
  | Redis | 58379 |
  | Mailpit | 58025 and 58026 |
  | API | 58000 |
  | Web | 58173 |
  | k3d | 58443 |

  Parallel story agents get their own port blocks from 59000 up, and their own compose project names, `pc-<story>`.
- Orchestrator helpers live in `/home/bisharah/ITC/faithtech/pc-tools/`, outside the repo: `merge_story.sh`, `tick.py`, `plan_commit.sh`.
