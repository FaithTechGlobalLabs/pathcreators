# ADR-013: M0 go/no-go — GO

| | |
| --- | --- |
| **Status** | **Accepted: decided by the orchestrator under full autonomy ([ADR-011](ADR-011-autonomous-local-first-delivery.md)) on 2026-11-29** |
| **Story** | E02.S5 (M0) |
| **Inputs** | E02.S1–E02.S4 spikes, ADR-001 to ADR-012 |

## Decision

**GO.** The architecture is accepted, and E05 onwards proceed at full pace.

These ADRs are accepted at this review:
- **ADR-002**: custom FastAPI streaming gateway, not LiteLLM as the proxy.
- **ADR-008**: provider pool with tiers, failover and Anthropic⇄OpenAI translation.
- **ADR-009**: Creator branding through supported Claude Code extension points; attribution reads "runs Claude Code".

ADR-001, ADR-003 to ADR-007, ADR-010, ADR-011 and ADR-012 were already accepted.

## Evidence

| Assumption | Outcome | Evidence |
| --- | --- | --- |
| A-1: Claude Code works through a custom gateway | **Yes**, against mock upstreams. The real Claude Code CLI streamed, ran tools, survived a 286 s session, and recovered when the primary was SIGKILLed mid-stream. | E02.S1 tests (39), scripted evidence in `spikes/E02.S1/evidence/` |
| A-2: the upstream may back a multi-user gateway | **Closed by owner decision** (ADR-010): internal use, API key pool plus provider pool, no seats | ADR-010 |
| A-3: shared Mobbin account via a gateway | **Closed by owner decision** (ADR-010). The MCP spike works against a fake Mobbin API. | ADR-003, E02.S2 tests (15) |
| A-4: a GitHub App can create repos and invite collaborators | **Yes**, against a fake GitHub that matches GitHub's REST schemas. Limits are documented. | ADR-004, E02.S3 tests (48) |
| A-5: one cluster and one DB server host a medium event | **Yes** on k3d. Isolation was verified in 71 checks. Cost is about $5.70 per team per month typical, as an estimate. | ADR-005 |
| A-6: Miro boards editable without accounts | **Open until go-live.** The feature is built behind a switch (board per team, or a frame per team). | ADR-007, go-live G-21 |
| A-7: Pathfinder ecosystem link | Reduced to a navigation link, which is optional | ADR-006 |
| A-8: Claude Code can be branded through extension points | **Yes**: plugin, skill, command, status line, output style and hook were all verified | ADR-009 |
| A-9: non-Claude models via translation | **Plausible.** Translation works against a mock OpenAI-compatible upstream. Real model quality is gated per event by the GW-15 capability test. | ADR-008 |

## Risks carried past M0

These risks can only be retired at go-live (`docs/ops/go-live.md`):

- Real upstream behaviour: rate limits, model behaviour, and how Claude Code tolerates real 429s.
- Real Mobbin and Miro limits.
- Email deliverability.
- DigitalOcean cost.
- Real-device installer trust (scripted install, no certificates).
- GitHub Free and Actions minutes.

The upstreams stay pluggable, and every vendor sits behind an interface with a local fake, so a go-live surprise means configuration or adapter work, not a re-architecture.

## Consequences

- E06 (the AI gateway) builds directly on the E02.S1 spike's adapters, pool and translation, promoted into `backend/src/pathcreators/gateway/**`.
- E07 reuses the E02.S3 fake GitHub and the team-namespace manifests.
- The requirements are updated to v2.5 with these outcomes.
