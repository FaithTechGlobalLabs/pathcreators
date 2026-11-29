# ADR-003: Mobbin distribution through the design gateway

**Status:** Accepted — owner decision ([ADR-010](ADR-010-internal-use-upstreams-and-accounts.md)), 2026-11-28 · Option A chosen
**Date:** 2026-11-28 · **Covers:** A-3, D-02, C-10, DES-01…DES-07 · **Story:** E02.S2

## Context

C-10 assumes FaithTech holds one Mobbin organisation account and PathCreators distributes it to builders through a hosted MCP endpoint (the design gateway). A-3 says Mobbin must allow that and expose an API or MCP the gateway can call. The owner decided (ADR-010) that PathCreators is internal-only, for the owner's own people, and approved the shared Mobbin organisation account behind the design gateway. Mobbin's written confirmation is no longer required.

## Public evidence (desk research, public pages only, read 2026-11-28)

| Source | Finding |
| --- | --- |
| https://mobbin.com/terms (effective 16 May 2026) cl. 4.1 | "Do not share your account details or give others access to your account." and "any form of account sharing (i.e. one account used by multiple users) is strictly prohibited." |
| same, cl. 4.2 | "The Team and Enterprise Plans work on the basis of 'seats'." Membership features "may be assigned and shared among the users within the number of seats". |
| same, cl. 3.5 | "resell, sublicense or lease access to the API or MCP Services" is prohibited; API/MCP "provided for (i) your personal or internal business use". |
| same, cl. 3.2 | Prohibits unauthorised scrapers/bots and any attempt to "aggregate, 'mirror', cache, archive or re-host any materials". |
| https://mobbin.com/pricing (read 2026-11-28) | Free: no MCP/API. Pro $10-15/mo single member, MCP only. Team $16-24/member/mo, adds REST API. Enterprise custom, unlimited members, SAML/SCIM. Education: 50% off Pro. No non-profit discount listed. |
| https://mobbin.com/llms-full.txt (read 2026-11-28) | REST API: workspace API key as Bearer, Team/Enterprise only, 60 requests/60 s per workspace. MCP at https://api.mobbin.com/mcp (Streamable HTTP), OAuth (not an API key), Pro+, 60 requests/60 s per user. |
| https://docs.mobbin.com/api-reference (read 2026-11-28) | `POST /v1/screens/search` (query, platform ios/web, limit up to 100). 401 bad key, 403 plan, 429 rate limit. No caching guidance; image URLs carry `url_expires_at`. |
| https://docs.mobbin.com/mcp/features (read 2026-11-28) | Tools: search_screens, search_flows, search_sections plus saved-content tools. "Image URLs expire after 30 days." |

What this means for the design:

1. Mobbin's own MCP uses per-user OAuth, so a gateway cannot proxy it with one identity. The route that fits a server-side credential is the **REST API with a Workspace API key** (Team or Enterprise).
2. The rate limit of 60 requests/60 s per workspace is a hard ceiling shared by all teams. The gateway needs per-team quotas well below it, and queueing.
3. No caching or persistence (cl. 3.2, DES-07). Image URLs expire, so nothing should be persisted anyway.
4. Serving results to non-account holders (DES-06) goes further than builders-only use through the gateway and is not covered by this decision.

### Accepted risk

Cl. 4.1 (no account sharing), cl. 3.5 (API/MCP for "personal or internal business use", no sublicensing) and cl. 3.2 (no caching) could be read as covering this use. The owner accepts that risk on the basis that PathCreators is internal-only and not distributed; see [ADR-010](ADR-010-internal-use-upstreams-and-accounts.md) (Decision 1 and 4, Consequences). If Mobbin objects, we switch the design gateway off: the `MobbinClient` interface keeps that a configuration change.

## Options

A. **Org API key via design gateway, builders only (D-02 default).** Gateway calls REST API server-side; builders reach it via MCP with their builder token.
B. **A plus team-page search for all participants (DES-06).** More redistribution; needs explicit permission.
C. **Fallback (requirements §14):** drop the design gateway and link teams to Mobbin's free tier (no MCP/API; per-person signups, outside our control), or negotiate a non-profit/event licence (possibly Enterprise-style terms with an explicit redistribution grant).

## Decision

**Option A**: the org Workspace API key via the design gateway, builders only (D-02), on the REST API. Owner decision of 2026-11-28 (ADR-010). Option B is not built. Fallback C remains the exit if Mobbin objects or the plan is not bought. The design gateway sits behind the `MobbinClient` interface (spike in `spikes/E02.S2/`), so switching is configuration.

## Consequences

- Needs a Team or Enterprise plan and a workspace API key. That costs money (per seat), so buying it is a human decision.
- Credential lives server-side only (DES-01); never in tool results or logs.
- Design quota per team must sum below 60 req/min; load estimate (EVT-02) must include Mobbin.
- *Implementation note (E10.S1):* the design gateway enforces the workspace limit itself, in
  Redis across replicas: `design_org_requests_per_minute`, **default 50**, ten under Mobbin's
  hard 60/60 s, because our rolling window and Mobbin's need not line up and people using the
  account directly share the same 60. Each team also has a rate (`design_team_requests_per_minute`,
  default 10), and a Mobbin 429 pauses every team until its `Retry-After`.
- No caching or persistence of Mobbin results or images (DES-07) unless Mobbin permits.
- The spike's live call is BLOCKED only on that credential. Everything else (terms, approval) is settled.

## Optional questions for Mobbin

ADR-010 makes the Mobbin email optional; nothing waits on it. If the owner sends it (draft in `docs/ops/human-inputs.md` §3.2), these answers would refine limits and operations:

1. Which plan and how many seats does a server-side Workspace API key need?
2. Is 60 requests/60 s per workspace the limit for our plan, and can it be raised for an event window?
3. May we cache search results or image URLs, and for how long? What may builders do with images after the event?
4. May non-builder participants see results on a team page (DES-06)?
5. Is there a non-profit or event discount?
6. Attribution, branding or data-use conditions; any limits on logging usage per team.
7. Contact for abuse, key revocation and event-day escalation.

Trademark and licence review remains with FaithTech.

## Amendment (2026-11-29, E10.S3)

Option B (a search view on the team page for participants without a Mobbin seat, DES-06) is now **built but switched off** outside local development. It runs through the same design gateway service, quotas, workspace limits and metering as the builders' MCP tools, and keeps the same licence rules: no caching, nothing stored, images loaded by the browser from Mobbin's hosts only, Mobbin credited. The switch is `PATHCREATORS_INSPIRATION_WEB_SEARCH`. Turning it on in staging or production needs Mobbin's written confirmation of D-02 (go-live G-20b). Until then the decision above stands: option A, builders only.
