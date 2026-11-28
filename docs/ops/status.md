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

**In the merge queue:** E01.S1 local skeleton (fixing review findings) and E02.S1 Claude gateway spikes (fixing review findings).

## Decisions taken by the orchestrator

| Decision | Record |
| --- | --- |
| E03.S1.T2 (FaithTech approval) closed. The shell ships a plain "PathCreators" text wordmark until FaithTech approves. | go-live G-40 |
| Miro: board per team through our own app, with a per-event switch to frame-per-team | ADR-007 |
| Installer trust: checksum-verified scripted install plus a minisign-signed `SHA256SUMS`. No certificates for launch; signing stays optional in the pipeline. | `docs/vendor/code-signing.md`, go-live G-22 |
| E02.S2.T2 is done-locally against the fake Mobbin backend | go-live G-20 |
| E03.S2 depends only on E03.S1.T1 and T3. E04.S1 depends only on E02.S4.T1 and takes over the email service from E04.S3. | plan |

## Next dispatch

Once E01.S1 merges:
- **E03.S2** (critical path)
- **E01.S2**: CI, Terraform written and validated without `apply`, Helm on k3d as staging
- every other story that `dag.py ready` releases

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
