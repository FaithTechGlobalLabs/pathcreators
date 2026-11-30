# ADR-011: Autonomous, local-first delivery

| | |
| --- | --- |
| **Status** | **Accepted: decided by the project owner on 2026-11-28** |
| **Deciders** | Project owner, recorded by the orchestrator |
| **Affects** | handover-executor §4.2, §6.3, §7; E02.S5 (M0); every story that needs an external account |

## Context

Several inputs don't exist yet and will not arrive until the build is finished:

- H1: a repo remote
- H2: a GitHub org
- H3: DigitalOcean
- H4: a domain
- H5: Anthropic keys
- vendor replies
- a real pilot team

The owner wants the whole solution built anyway, without waiting.

## Decision

1. **The orchestrator decides everything.** That includes the M0 go/no-go (E02.S5). It decides on the evidence and records each decision in an ADR or in `docs/ops/status.md`. It never stops to ask the owner and never sits idle waiting for a human.
2. **Every missing input gets a local stand-in.** The feature is built fully behind its interface and verified against that stand-in:

   | Missing input | Local stand-in |
   | --- | --- |
   | Repo remote (H1) | A local bare repo, first on bosh, then (from 2026-11-30, when the build moved to the owner's Mac) at `/Users/macbosh/ITC/faithtech/pc-remote.git` |
   | Staging (H3, H4) | k3d (`pc-dev` cluster) with local DNS (`*.localtest.me` or nip.io-style names resolving to 127.0.0.1) and self-signed or local-CA TLS |
   | GitHub org and GitHub App (H2) | A fake GitHub API server, plus a local git server for repos |
   | Anthropic and other LLM upstreams (H5) | Mock Anthropic and OpenAI-compatible upstreams, as in the E02.S1 spike |
   | Mobbin, Miro, SMTP | Fakes behind their client interfaces. Mail goes to Mailpit. |
   | Pilot team (E15) | A simulated event with synthetic teams and builders, driven by scripts |

3. **A task is `[x]` only when its acceptance criteria are verified locally.** A story verified this way is "done-locally". `docs/ops/go-live.md` lists exactly what going live needs: which secret file, which command, which account.
4. **The merge queue is unchanged** (§6.3). Every story gets an independent review by a fresh subagent, the real findings are fixed, local CI must be green, and then the story is squash-merged.

## Hard limits that remain

These need the owner's accounts, so the orchestrator never does them:

- Spend money.
- Create paid cloud resources.
- Contact vendors or people.
- Publish anything, including pushing to a public remote, publishing packages or touching public DNS.

## Consequences

- "Done" means verified locally, not live. The go-live checklist is the bridge to production and is part of `docs/ops/FINAL.md`.
- Some risks can only be retired at go-live, and stay open in the status file until then. They are:
  - the behaviour of real upstreams (rate limits, model behaviour)
  - real vendor limits
  - email deliverability
  - real-device installer trust
