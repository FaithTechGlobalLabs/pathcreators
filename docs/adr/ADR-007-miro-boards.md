# ADR-007: Miro boards for teams

- **Status:** Accepted — orchestrator decision under full autonomy ([ADR-011](ADR-011-autonomous-local-first-delivery.md)), 2026-11-28
- **Date:** 2026-11-28
- **Story:** E02.S4.T2 · **Covers:** A-6, D-03, BRN-01, BRN-02 · **Informs:** E08.S1 (`miro_access_token` in the secrets manifest)

## Context

D-03 default: a board per team, created from a FaithTech template through the Miro API, shared as "anyone with the link can edit", embedded on the team page, handed over at close. Fallback: one shared board with a frame per team, if per-team boards need paid seats. A-6: members can open and edit without their own Miro accounts.

Desk research on public docs only; nothing was created or tried in a Miro account. Everything below marked "to confirm" must be checked with FaithTech's Miro admin or on a test team before the decision is final.

## Decision drivers

- Members open the board in one click, **without an account** (BRN-01).
- Teams cannot overwrite each other (BRN-02).
- Cost per event stays small and predictable; no per-builder seats.
- Automatable (no organiser clicks per team).
- Board can be exported/handed over at close.

## Evidence (all read 2026-11-28)

| Topic | Finding | Source |
|---|---|---|
| Copy from template | `PUT /v2/boards?copy_from=<boardId>`; body optional: `name` (1-60 chars), `description`, `teamId`, `policy.sharingPolicy`, `policy.permissionsPolicy`. Scope `boards:write`. Rate-limit **Level 4**. Response omits project; placing in a project needs a second request. | https://developers.miro.com/reference/copy-board-1 (also https://developers.miro.com/reference/copy-board returned 404 from the fetch tool) |
| Sharing policy | `sharingPolicy.access` (`private`/`view`/`comment`/`edit`): "anyone with the board URL", no sign-in for `view`; `teamAccess`, `organizationAccess` same enum; `inviteToAccountAndBoardLinkAccess` (`viewer`...`guest`, `no_access`). Effective access is the highest of public/team/org/direct. Some settings fall back to defaults when the team is not in an organization. | https://developers.miro.com/reference/rest-api-policy-data-model |
| Public edit without account | Plan table: **Free** visitors view only, no guest role; **Starter** "boards can be shared publicly for visitors to edit without signing in"; **Business/Enterprise** also signed-in guests (no seat) and visitor editing. | https://miro.com/pricing/ |
| Anonymous editing, community | Moderators: with Share set to "Anyone with the link: Can edit", people edit as anonymous guest editors without an account; enabling it does not change subscription cost (2025 answer). Reports of sign-in prompts exist (cookies, or using the Guests feature instead of public access). Miro help articles on this returned HTTP 403 to our fetcher, so the official wording is **to confirm**. | https://community.miro.com/ (search result threads "anonymous guest editors 400", "editing via public link 12359"); https://help.miro.com/hc/articles/360012524559 (403, not read) |
| Auth to call the API | Needs a Miro Developer team and an app (OAuth); install on the team; optionally expiring tokens (access 1 h, refresh 60 days, each refresh rotates the pair; cannot be switched back). | https://developers.miro.com/docs/rest-api-build-your-first-hello-world-app |
| Rate limits | Credit based: Level 1 = 50, L2 = 100, L3 = 500, L4 = 2,000 credits per call. Documented limit on the SDK page: 100,000 credits/min, 1,000,000/h; older docs say 10,000/min; REST figure **to confirm** from the `X-RateLimit-Limit` response header. At L4, 100k/min allows about 50 copies a minute; fine for tens of teams. | https://developers.miro.com/docs/rate-limiting (Web SDK page); https://developers.miro.com/docs/rate-limits (SCIM only) |
| Plans and price | Free $0, **3 editable boards** (more boards stay read-only); Starter $8 per member per month (yearly); Business $20; Enterprise from 30 members, custom. | https://miro.com/pricing/ |
| Non-profit | 30% off any paid plan, apply via form, "approved within 10 days". Education plan is free for accredited institutions. | https://miro.com/npo/ |
| Embedding | Live Embed supports iframe with a direct board link, plus a view-only mode. Public-board requirement and sign-in behaviour of the iframe not read (index page only). **To confirm.** | https://developers.miro.com/docs/live-embed |
| Pathfinder | Pathfinder's public front end shows a "Team Miro Board" panel and references a board-creation function. That suggests Pathfinder has, or planned, some Miro integration; it does not show that a working flow, app or template exists. Not relied on. | Public page, passive look, 2026-11-28 |

Board handover at close (export to PDF/CSV, or transferring ownership) was not verified in public docs; **to confirm**. Boards copied by the API belong to the team of the app token's owner, so FaithTech retains them unless transferred.

## Options

**A. Board per team from template (D-03 default).** One `PUT /v2/boards` per team at team creation, `sharingPolicy.access = edit`, name `PathCreators — <team>`, embed iframe on the team page.
- Needs: Starter or above on the FaithTech Miro team/org (public visitor editing is not on Free; Free also caps editable boards at 3).
- Cost: no per-builder seats if visitors edit anonymously. One paid seat (the owner/app installer), or whatever FaithTech's current plan already has. Starter yearly is about $8 per seat per month before non-profit discount.
- Risk: public link edit means anyone who gets a link can edit/delete; mitigate by unguessable links, board backups, and a template reset script.

**B. Reuse Pathfinder's Miro token/app or flow.** Pros: no second Miro app. Cons: couples PathCreators to another team's internals and credentials, needs their contract and support, and we do not know that a working flow exists. Rejected for the same reason as Pathfinder sign-in ([ADR-006](ADR-006-own-sign-in.md), [ADR-010](ADR-010-internal-use-upstreams-and-accounts.md)): PathCreators stays independent.

**C. Fallback: one shared board, one frame per team.** Manual or API-created frames; link jumps to frame. Pros: works on any plan with a single board; no copy API. Cons: teams can overwrite each other (BRN-02 not met), a single board gets heavy, frame deep-links are awkward, no clean handover.

## Decision

**Option A, behind a switch.** A board per team from our own template via PathCreators' own Miro app, behind `create_team_board(team) -> {board_id, view_link, embed_url}`. Option C (one shared board, a frame per team) is a per-event configuration value, so the go-live check below can flip it without code changes. E08 verifies both against a local fake Miro API. The one-hour pilot check and the Miro plan/app install are go-live items (`docs/ops/go-live.md`).

## Recommendation (as researched)

Adopt **A** conditional on confirming that (1) FaithTech's Miro plan allows visitor editing with "anyone with the link", and (2) an anonymous visitor can edit inside the embedded iframe. Use **PathCreators' own Miro app** (installed on the FaithTech Miro team by its admin) and **our own template board**, not Pathfinder's token, app or template: independence, same reasoning as sign-in ([ADR-006](ADR-006-own-sign-in.md)). If FaithTech's Miro admin offers an existing template, we copy it into our own template board. Choose **C** only if (1) fails and no plan upgrade is approved. Keep the Miro integration behind one function `create_team_board(team) -> {board_id, view_link, embed_url}` so A and C swap cleanly.

A pilot check (an hour, owner-run on a test team): create a board by copy, set access `edit`, open the link in a private window, edit, embed in an HTML page, and verify behaviour. This settles A-6.

## Consequences

- E08.S1 can proceed with A against a test team, with our own app and its `miro_access_token`.
- If expiring tokens are used we need a refresh job and secure storage of the rotating refresh token.
- Cost line: Starter seat(s) for the Miro owner account; ask for non-profit pricing (30%).
- Board lifecycle needs a story: archive/export at close, delete after retention period.

## Questions for Miro / FaithTech's Miro admin (exact)

1. Which Miro plan is the FaithTech team/org on today (Free / Starter / Business / Education / NPO)? Who owns the account and is allowed to install an app?
2. Is the board already embedded on the FaithTech website a public "anyone can edit" board? Which board is the template, and may we copy it?
3. May PathCreators install its own Miro app on the FaithTech team, and who approves it? Is there an existing FaithTech template we may copy into our own template board?
4. On our plan, does "Anyone with the link: Can edit" let someone with **no Miro account** edit (including in the Live Embed iframe)? Is the organisation setting that can disable public sharing off?
5. Are there limits on how many boards, visitors or concurrent editors per board on our plan (3 editable boards on Free)? What happens to old boards after the event?
6. Does the copy-board API work with a team-level Developer app token for our plan, and which `teamId` / project should copies land in? What is the real REST rate limit (`X-RateLimit-Limit`)?
7. Do we qualify for NPO pricing (30%)? If we upgrade, which plan and for how many seats?
8. How do we hand a board to the team at the close: export (PDF/CSV/image), ownership transfer, or a copy into their own account?
9. Can we restrict who can delete a board or its frames when anonymous editing is on (permissionsPolicy: `copyAccess`, `sharingAccess`)?

## Open questions

- Whether anonymous editors in the iframe work in all supported browsers and in embedded-cookie-restricted contexts (Safari): test during the pilot check.
- Moderation: how to recover a vandalised board (version history on our plan?).
