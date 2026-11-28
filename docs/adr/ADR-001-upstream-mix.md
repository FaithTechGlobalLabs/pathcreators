# ADR-001: Upstream mix for the AI gateway

- **Status:** Accepted — owner decision, see [ADR-010](ADR-010-internal-use-upstreams-and-accounts.md) (2026-11-28).
- **Date:** 2026-11-28
- **Deciders:** Project owner (ADR-010)
- **Story / requirements:** E02.S1 · D-01, A-1, A-2, C-12, GW-03, GW-04, GW-12, GW-13
- **Related:** ADR-002 (gateway approach), ADR-008 (provider pool + translation), ADR-009 (Creator branding), ADR-010 (owner decision: internal use, upstreams, no subscription seats)

## Context

PathCreators gives builders Claude Code with no Anthropic login on their devices. Each device holds only a PathCreators builder token. Claude Code points at the PathCreators AI gateway (`ANTHROPIC_BASE_URL` plus an `apiKeyHelper` that prints the builder token). The gateway checks the builder, team, event window and quota, then forwards the request to an upstream credential the owner's organisation holds (C-12, GW-03, GW-04).

D-01 asks which upstreams sit behind that gateway and in which tier. The E02.S1 spikes showed that the technical path works with the real Claude Code CLI against mock upstreams (ADR-002, ADR-008).

**Scope (ADR-010).** PathCreators is internal. It serves the owner's own people and is not distributed, resold or offered as a product. The builders are the owner's own authorised users, and usage is billed to the owner's own accounts.

### What Anthropic's public documentation says (read 2026-11-28)

1. **The gateway mechanism is documented and supported.** Claude Code has an LLM-gateway mode. `ANTHROPIC_BASE_URL` points at the gateway. An `apiKeyHelper` value is sent both as `x-api-key` and as `Authorization: Bearer`. The docs list the endpoints and headers a gateway must handle.
   - <https://code.claude.com/docs/en/llm-gateway>
   - <https://code.claude.com/docs/en/llm-gateway-connect>
   - <https://code.claude.com/docs/en/llm-gateway-protocol>
2. **The Claude Code terms on offering Claude Code to others, and the carve-out for a customer's own authorised users,** are quoted once, in [ADR-010 § Context](ADR-010-internal-use-upstreams-and-accounts.md#context) (source: <https://code.claude.com/docs/en/legal-and-compliance>). This ADR does not repeat them. The owner's decision rests on the carve-out: keys provisioned for "the customer's own authorized users", billed to the key owner and not resold or intermediated.
3. **The Commercial Terms** cover use of the API under an organisation's own account (<https://www.anthropic.com/legal/commercial-terms>). The Usage Policy applies to every user (<https://www.anthropic.com/legal/aup>).
4. **The Claude Code licence** is "© Anthropic PBC. All rights reserved. Use is subject to Anthropic's Commercial Terms of Service." Source: <https://github.com/anthropics/claude-code/blob/main/LICENSE.md>.
5. **Cloud-provider Claude** (Bedrock, Vertex/Agent Platform, Foundry) runs under the cloud provider's agreement with the owner's cloud account.
6. **Anthropic does not support non-Claude models behind Claude Code.** The gateway overview says Anthropic "doesn't support routing Claude Code to non-Claude models through any gateway" (<https://code.claude.com/docs/en/llm-gateway>). "Not supported" means no help from Anthropic if it breaks; the GW-15 capability test (ADR-008) decides whether a given model is good enough for an event.
7. **Anthropic's own gateway exists but does not fit today.** The *Claude apps gateway* (`claude gateway`) gives SSO sign-in, per-group model access, spend limits and failover across Anthropic API, Bedrock, Vertex and Foundry upstreams. It requires the gateway to resolve to **private-network addresses only** and needs a corporate OIDC IdP. Builder laptops on venue Wi-Fi do not meet that. Source: <https://code.claude.com/docs/en/claude-apps-gateway>

## Decision drivers

- **Builders hold no upstream credential** (GW-04) and need no Anthropic account or payment.
- **Cost control:** spend caps per event and team (D-06), and visibility in the Anthropic Console.
- **Resilience:** one upstream outage or rate limit must not stop an event (GW-14).
- **Low setup cost.** Credits or discounts help.
- **Pluggable upstreams** (C-12), so the provider mix can change by configuration if a vendor objects (ADR-010 accepted risk).

## Options considered

| # | Upstream | Outcome |
| --- | --- | --- |
| 1 | **Anthropic API key pool.** One owner organisation, a PathCreators workspace with spend limits, several keys. | **Chosen, tier 1** (ADR-010). Documented gateway path. Console spend limits and usage reports per workspace and key. |
| 2 | **Cloud-provider Claude** (Bedrock / Vertex). The owner's cloud account. | **Chosen, failover tier** (ADR-010). Separate capacity, possible cloud credits. |
| 3 | Claude subscription seats shared through the gateway | **Rejected by the owner and removed** (ADR-010). Not an upstream type, not a configuration value, no code path. |
| 4 | Enterprise agreement / custom terms with Anthropic | Not needed for the internal scope. Stays available if the owner ever wants one (the Anthropic email is optional, ADR-010). |
| 5 | Each builder brings their own Anthropic key or cloud credential | Not the default: it breaks the promise that builders need no account or payment. Builders can still sign in with their own account, because Creator never restricts Claude Code's built-in sign-in methods (ADR-009). |
| 6 | **Other LLM server providers via translation** | **Chosen, gated.** Enabled per event only after the GW-15 capability test passes on that exact provider and model (ADR-008). |

## Decision

As decided by the owner in ADR-010:

- **Tier 1: Anthropic API key pool.** One owner organisation. A dedicated PathCreators workspace with a monthly spend limit. Two or more keys for rate-limit headroom, held only server-side (GW-04). The spike's mock pool runs two keys round-robin in tier 1 (ADR-008).
- **Failover tier: cloud-provider Claude** (Bedrock or Vertex), also to use any cloud credits.
- **Other LLM server providers:** enabled per event only after the GW-15 capability test passes (ADR-008).
- **Subscription seats: removed.** There is no `subscription` upstream type in the gateway (`spikes/E02.S1/gateway/adapters.py` rejects unknown types), the data model or any admin screen.
- Upstream types are `anthropic_api`, `cloud_claude` and `other_provider` (ADR-010). The spike's adapter names (`anthropic`, `vertex`, `bedrock`, `openai_translate`) map onto these.

## Consequences

- E06.S2 builds the tier 1 adapter. The ADR-002/ADR-008 code paths are already proven against mocks. Nothing waits on an Anthropic reply.
- **Accepted risk (ADR-010):** if Anthropic objects to this use, the response is to stop that upstream. The gateway is upstream-agnostic (C-12), so changing the provider mix is configuration, not a rebuild.
- The Console setup (organisation, PathCreators workspace, spend limit, keys) is a human task (H5) and needs the owner's approval before spending money.

## Optional questions for Anthropic

ADR-010 makes the Anthropic email optional. If the owner sends it, these are still useful; none blocks M0:

1. **Gateway requirements.** Any technical or policy expectations for an internal gateway: per-user identification passed to Anthropic, per-user rate limits, abuse handling, keeping metadata only and no content (our default, GW-10), data retention, Zero Data Retention eligibility.
2. **Rate limits and capacity.** Which usage tier and limits apply to a new org, and how fast they can be raised. Planning size: 50 teams × 6 builders in parallel during an event window (D-04 medium). Are several keys in one workspace the right way to get headroom?
3. **Credits.** Non-profit, education or event credits or discounts.
4. **Branding.** Creator says "runs Claude Code" in plain text and launches the unmodified CLI with a plugin, status line and output style (ADR-009). Anything to change?
5. **Non-Claude models.** Is routing some sessions to non-Claude models through our gateway merely "not supported"? (Shared with ADR-008.)

## Evidence

- Spike code and runs: `spikes/E02.S1/` (README), ADR-002, ADR-008.
- Owner decision and the quoted Anthropic terms: [ADR-010](ADR-010-internal-use-upstreams-and-accounts.md).
- Anthropic sources (read 2026-11-28):
  - Legal and compliance: <https://code.claude.com/docs/en/legal-and-compliance>
  - LLM gateway: <https://code.claude.com/docs/en/llm-gateway>
  - Gateway connect: <https://code.claude.com/docs/en/llm-gateway-connect>
  - Gateway protocol: <https://code.claude.com/docs/en/llm-gateway-protocol>
  - Claude apps gateway: <https://code.claude.com/docs/en/claude-apps-gateway>
  - Commercial Terms: <https://www.anthropic.com/legal/commercial-terms>
  - Usage Policy: <https://www.anthropic.com/legal/aup>
  - Claude Code licence: <https://github.com/anthropics/claude-code/blob/main/LICENSE.md>
- These pages change often. Re-check them before the M0 review.
