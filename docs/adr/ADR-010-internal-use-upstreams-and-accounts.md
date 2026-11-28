# ADR-010: Internal use only — upstream pool, shared vendor accounts and our own sign-in

| | |
| --- | --- |
| **Status** | **Accepted — decided by the project owner, 2026-11-28** |
| **Deciders** | Project owner (recorded by the orchestrator) |
| **Affects** | D-01, A-2, A-3, A-7, C-2, C-10, C-12, GW-12; ADR-001, ADR-003, ADR-006, ADR-008; E02.S1, E02.S2, E02.S4, E04.S1, E06, E10 |
| **Supersedes** | The "subscription seats only if Anthropic confirms" default (implementation-plan §12, handover §7) and the "Pathfinder OIDC" auth direction |

## Context

Sprint 0 research checked the vendors' public terms:

- **Anthropic.** Claude Code's *Legal and compliance* page (https://code.claude.com/docs/en/legal-and-compliance, checked 2026-11-28), under "Can customers offer Claude Code in their products?": *"Unless we've mutually agreed otherwise … Customers may not pay for, resell, or intermediate Claude usage on their end users' behalf. Each end user must authenticate with their own Anthropic API key, Claude subscription plan credentials, or 3P inference provider credential … That usage is billed directly to the end user."* It has a carve-out for keys used by "the customer's own authorized users", billed to the key owner and "not resold or intermediated". Sharing subscription credentials is prohibited for individual plans.
- **Mobbin.** Terms (https://mobbin.com/terms, checked 2026-11-28), cl. 4.1: *"any form of account sharing (i.e. one account used by multiple users) is strictly prohibited."* Cl. 3.5 limits API/MCP use to "personal or internal business use" and bans reselling or sublicensing. Cl. 3.2 bans caching.
- **Pathfinder.** It has no OIDC/OAuth provider PathCreators could use. It signs users in with Supabase email/password.

## Decision

The owner decided:

1. **PathCreators is internal.** It serves the owner's own people and is not distributed, resold or offered as a product.
2. **Claude upstreams: an API key pool plus other LLM server providers.** The gateway uses an Anthropic API key pool (tier 1) and cloud-provider Claude / other LLM server providers (the provider pool, ADR-008). Non-Claude providers are still enabled per event only after the GW-15 capability test.
3. **Claude subscription seats are removed for good.** They are not an upstream type, are not a configuration option, and no code path, data model value or admin screen offers them. This goes further than "off by default".
4. **The shared Mobbin organisation account is used behind the design gateway** (C-10, ADR-003).
5. **PathCreators has its own accounts and sign-in.** It does not depend on Pathfinder auth. The mechanism is chosen in ADR-006: email magic link plus a one-time code, behind an `IdentityProvider` interface.
6. **The Anthropic, Mobbin and Pathfinder emails are optional.** None of them blocks E06, E10, E04 or M0. The drafts stay in `docs/ops/human-inputs.md` in case the owner wants to send them.

## Consequences

- E06 and the M0 go/no-go no longer wait on an Anthropic agreement. E10 no longer waits on Mobbin. E04.S1 no longer waits on the Pathfinder team.
- **Accepted risk.** The owner accepts that the quoted terms might be read as covering this use. If Anthropic or Mobbin object, the response is to stop that upstream or the design gateway. The gateway keeps upstreams pluggable, so changing the provider mix is configuration, not a rebuild.
- Upstream types in requirements and the data model are `anthropic_api`, `cloud_claude` and `other_provider`. There is no `subscription` value.
- Creator still never restricts Claude Code's built-in sign-in options and says "runs Claude Code", not "powered by Claude Code" (ADR-009).
- The orchestrator still asks before spending money (API credits, Mobbin plan, certificates), creating cloud resources, touching DNS, publishing, or contacting any vendor.
