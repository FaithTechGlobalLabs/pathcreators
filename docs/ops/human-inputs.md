# Human inputs needed (H1–H8) and vendor email drafts

**Owner:** executor/orchestrator agent · **Last updated:** 2026-11-28 · **Status:** waiting on a human for every item below

This page is the single ask to a human. Nothing here has been sent: agents never contact vendors or external parties. A human answers sections 1 and 2, sends the drafts in section 3 from a FaithTech address, and records replies as described in section 4.

The build is not blocked on day one. Everything that doesn't need these inputs is already running (see [`status.md`](./status.md)).

---

## 1. Inputs H1–H8

Answer inline (edit this file or reply to the orchestrator). Secret values go **only** into `./.secrets/<name>` on the build machine, never in this file, a chat message or a commit.

| # | What we need | Needed by | What happens until then | Answer |
| --- | --- | --- | --- | --- |
| **H1** | Where the PathCreators repo lives (e.g. a FaithTech GitHub org repo) and push access for the agents (a deploy key, a bot account or a fine-grained token in `.secrets/`) | Merge queue, CI (E01.S2) | Work stays local on the build machine. The orchestrator is the merge queue. No pushes. | |
| **H2** | A **sandbox GitHub org** for spikes and staging, and permission to create a GitHub App in it | E02.S3, E07.S2 | Those stories wait | |
| **H3** | DigitalOcean account/team, a separate staging project, and an API token in `.secrets/digitalocean_token`. Confirm the staging spend ceiling you're comfortable with (estimate comes from E01.S2/E02.S3). | E01.S2, E02.S3 | Infra stories wait. The local stack still works. | |
| **H4** | DNS control for `pathcreators.faithtech.com` (D-13 default), or a staging domain we may use | E01.S2 (TLS) | Staging can't get a public URL and TLS | |
| **H5** | Anthropic Console org access for FaithTech, a **PathCreators workspace with a spend limit**, and one API key for the spike in `.secrets/anthropic_api_key` | E02.S1 spike (end-to-end run against the real API) | The spike runs against a mock upstream only. Real streaming/tool-use/failover is unproven. | |
| **H6** | Who sends the vendor emails in section 3 (Anthropic, Mobbin, Pathfinder team, Miro), and who orders the code-signing certificates | E02.S1.T1, E02.S2.T1, E02.S4 | Drafts below wait to be sent. **Risk:** vendor answers gate E06/E10, and certificates take weeks. | |
| **H7** | A FaithTech contact for brand assets (official logo files, usage rights, lockup approval) and for approving the FaithTech skill content | E03.S1.T2, E09.S2 | We build on the brand discovered from the public site. Approval waits. | |
| **H8** | **Who reviews merges.** Name the human reviewer(s). Every story stops at "awaiting human review" until one of them approves. | Every story | **Nothing merges.** Story branches pile up in the queue, and dependent stories can't start. This is the hard gate on throughput. | |

### How to review a story (H8), while there is no remote

Each finished story sits on its own branch in this repo (`story/<id>-<slug>`), with CI already run locally by the orchestrator. To review:

```sh
cd /home/bisharah/ITC/faithtech/pathfinder-hackathon-management
git log --oneline main..story/<id>-<slug>     # commits
git diff main...story/<id>-<slug>             # the change
```

Then tell the orchestrator "approve `<id>`" (or what to change). It squash-merges as `feat(<id>): <title>`, ticks the plan and re-dispatches. Stories waiting for review are listed in [`status.md`](./status.md).

---

## 2. Decisions taken on defaults (no action needed unless you disagree)

Per implementation-plan §12, open decisions use their default until someone says otherwise:

| Decision | Default in use |
| --- | --- |
| D-01 upstream mix | Tier 1 Anthropic API key pool, tier 2 cloud Claude, others off. **Subscription seats stay off** until Anthropic confirms in writing. |
| D-02 Mobbin | Builders via MCP only |
| D-03 Miro | Board per team |
| D-04 scale | Medium: 50 teams × 6 |
| D-13 domain | `pathcreators.faithtech.com` |
| D-15 Creator name | "Creator" / `creator` |

---

## 3. Drafts to send

Send from a FaithTech address. Replace `[brackets]`. Each draft lists what we need back, so the reply can go straight into the ADR.

### 3.1 Anthropic: multi-user gateway terms, Console org, credits (E02.S1.T1 → ADR-001)

**To:** Anthropic sales / partnerships (via https://www.anthropic.com/contact-sales), or our account contact if we have one
**Subject:** FaithTech: Claude Code for volunteer build nights through a central gateway — terms question

> Hello,
>
> I'm [name], [role] at FaithTech, a non-profit community of Christian technologists. We run build nights ("Create" events) where small teams of volunteers, many of them first-time builders, build a working app in a day or a weekend.
>
> We're building **PathCreators**, an internal service that gives each team a ready-to-use toolbox. A central part of it is giving every builder access to **Claude Code on their own laptop**, paid for by FaithTech, so that no participant needs their own Claude account or payment method.
>
> **How it would work.** Each builder runs the official, unmodified Claude Code, configured with `ANTHROPIC_BASE_URL` pointing at a FaithTech-run gateway and a short-lived per-builder token (via `apiKeyHelper`). The gateway authenticates the builder, checks that their team is approved and the event is live, applies per-team quotas, and forwards the request to Anthropic using FaithTech's own API credentials, which never leave our servers. We store usage metadata only, not prompts or responses. Access ends automatically when the event closes. Expected scale: up to ~50 teams × 6 builders (~300 builders) per event, two events may overlap, several events a year.
>
> We'd be grateful for written answers to the following:
>
> 1. **Permitted upstreams.** Is the setup above permitted when FaithTech's gateway uses **Anthropic API keys** from FaithTech's Console organisation? Is it permitted with **Claude subscription seats** (Team or Enterprise) in any form? We assume not and won't enable it without your written confirmation.
> 2. **Terms that apply.** Which terms govern this use (Commercial Terms, Usage Policy, anything specific to redistributing access to end users)? Are there obligations toward the end users (e.g. age, acceptable-use notice, attribution) that we must pass on?
> 3. **Console setup.** Recommended structure: one FaithTech organisation with a dedicated PathCreators workspace and spend limit, and several API keys for rate-limit headroom. Is spreading load across several keys in one workspace acceptable, or should we request higher rate limits instead?
> 4. **Rate limits.** What tier/limits should we plan for ~300 concurrent Claude Code users in bursts? How do we request an increase ahead of an event?
> 5. **Credits.** Do you have non-profit, education or event credit programmes we could apply for?
> 6. **Cloud providers.** If we also route through Claude on Amazon Bedrock or Google Vertex AI as failover, does anything change in the answers above?
> 7. **Branding.** We launch Claude Code through a small FaithTech-branded wrapper ("Creator", shown as "PathCreators Creator · powered by Claude Code") that uses only documented extension points (plugin, skill, commands, hooks, status line, output style). Is that acceptable, and what attribution do you require?
>
> Happy to jump on a call. Thank you!
>
> [name], [title], FaithTech · [email] · [phone]

**What we need back:** a written yes/no on Q1 for each upstream, the terms that apply, rate-limit guidance, credits info, and any branding/attribution requirements. → ADR-001, ADR-009.

### 3.2 Mobbin: one organisation account distributed through a gateway (E02.S2.T1 → ADR-003)

> **Read first (from E02.S2 research, verified 2026-11-28):** Mobbin's public Terms (https://mobbin.com/terms) currently **forbid** what C-10 assumes. Cl. 4.1: "any form of account sharing (i.e. one account used by multiple users) is strictly prohibited." Cl. 3.5 limits the API/MCP to "personal or internal business use" and bans reselling or sublicensing access. Cl. 3.2 bans caching. So this email asks for a **written exception or a dedicated licence**, not a confirmation. Also from public docs: the REST API (`POST /v1/screens/search`, workspace API key, 60 requests/min per workspace) needs a Team or Enterprise plan. Mobbin's own MCP uses per-user OAuth, so it can't sit behind one FaithTech identity. No non-profit pricing is listed. Details: `docs/adr/ADR-003-mobbin-distribution.md` (story branch `story/E02.S2-mobbin-spike`).

**To:** Mobbin sales (Enterprise contact form on mobbin.com) — this is a licensing request, so sales rather than support
**Subject:** FaithTech non-profit: licence for event teams to search Mobbin through a FaithTech integration

> Hello Mobbin team,
>
> I'm [name] at FaithTech, a non-profit community of Christian technologists. We run build nights where volunteer teams, many of them first-time builders, build an app in a day or a weekend. We'd love them to use Mobbin for design inspiration.
>
> We're building an internal service (PathCreators) that gives each team a ready-made toolbox. For Mobbin, the idea is: FaithTech holds **one Mobbin workspace** and a FaithTech-run server calls your **REST API** with the workspace API key, so participants can search inspiration from Claude Code (and possibly a search view on their team page). Participants never see the key. We'd apply per-team limits, keep usage logs per team, and cut access when the event ends. Scale: up to ~300 participants per event, a few events a year.
>
> We've read your Terms and understand that, as written, account sharing (cl. 4.1) and providing API/MCP access beyond internal use (cl. 3.5) aren't allowed. So we're asking whether you'd offer a **licence or written exception** that covers this. Specifically:
>
> 1. **Permission.** Would you allow FaithTech to give time-limited event participants Mobbin search through a FaithTech integration, under a Team or Enterprise plan or a dedicated event/non-profit licence? If so, which plan, and how many seats would we need?
> 2. **API keys.** How are workspace API keys issued, and may one key serve a server acting on behalf of many end users?
> 3. **Rate limits.** Is 60 requests per 60 seconds per workspace the limit for that plan? Can it be raised for an event window?
> 4. **Who may see results.** Only the builder using Claude Code, or also team members in a web view who don't hold a Mobbin account?
> 5. **Caching and use of images.** May we cache results or image URLs at all (even for minutes)? May builders download or paste screenshots into prototypes during the event, and what may they do with them afterwards?
> 6. **MCP.** Is there a service-account or API-key route to your MCP server, or should we keep to the REST API?
> 7. **Conditions.** Attribution, data-use or logging conditions we must follow.
> 8. **Pricing.** Pricing for this use, and whether there's non-profit, community-event or hackathon pricing.
> 9. **Contact.** Who should we contact for key revocation or event-day issues?
>
> If this isn't possible, we'll simply point teams to Mobbin's own plans, but we'd much rather do it properly with you.
>
> Thank you,
> [name], [title], FaithTech · [email]

**What we need back:** a written licence or exception covering Q1 (with plan and seats), API key and rate-limit details, result-sharing and caching rules, pricing. → ADR-003. **If refused:** fallback from requirements §14 (drop the design-gateway MCP; teams use Mobbin directly, or negotiate later). That would remove C-10 / DES-* scope from E10.

### 3.3 Pathfinder team: sign-in for PathCreators (E02.S4.T1 → ADR-006)

> **Read first (from E02.S4 passive discovery, 2026-11-28):** Pathfinder signs in with **Supabase Auth (email + password)**, the site is built with Lovable, and `https://pathfinder.faithtech.com/.well-known/openid-configuration` returns 404. So **there is no OIDC provider today**. Supabase stores the session per browser, so a Pathfinder login won't carry over to a PathCreators sub-domain on its own. Pathfinder already has a "Team Miro Board" feature (edge function `create-miro-board`), see §3.4. Details: `docs/adr/ADR-006-pathfinder-auth.md` (branch `story/E02.S4-auth-miro-signing`). **Plan impact:** E04.S1 (critical path) builds sign-in behind an identity-provider interface. If there's no committed answer by the S0 demo, it ships the magic-link fallback first.

**To:** the Pathfinder product/engineering lead at FaithTech
**Subject:** PathCreators sign-in with Pathfinder accounts — how can we connect to your Supabase auth?

> Hi [name],
>
> We're building PathCreators, the build-night toolbox, as a sub-service of Pathfinder, and we'd like people to sign in with their **Pathfinder account** rather than create a new one. From the public site we can see Pathfinder uses Supabase Auth with email and password, and doesn't currently expose an OIDC provider. A few questions so we can pick the right integration:
>
> 1. **Providers.** Which sign-in methods are enabled in the Supabase project besides email and password (Google, magic link, others)?
> 2. **Pathfinder as an OAuth/OIDC provider.** Would you be willing to turn Pathfinder into an OAuth/OIDC provider (Supabase now has an OAuth-server option, or a small edge function) with PathCreators registered as a client? If so, who would set it up, and what issuer, endpoints and scopes would we use?
> 3. **Token hand-off instead.** If not, could Pathfinder issue a short-lived signed token or code that PathCreators verifies with a public key (JWKS)? Which signing keys does the project use (asymmetric JWT signing keys or the legacy shared secret)?
> 4. **User identifier.** Is the Supabase user id stable, so we can key on it? Is email verified at sign-up, and can users change it?
> 5. **Roles and teams.** Which roles or attributes could we receive (e.g. event manager, admin)? Is Pathfinder the source of truth for team membership, or would PathCreators own teams?
> 6. **Redirects and domains.** We'd use `staging.pathcreators.faithtech.com` and `pathcreators.faithtech.com`. Which redirect URIs need allowing, and who does it?
> 7. **Navigation.** Where could Pathfinder link to PathCreators, and who would add it? Do you want a link back?
> 8. **Stack plans.** Will Pathfinder stay on Lovable and Supabase for the next six months?
> 9. **Data sharing.** What's your policy on sharing user data (name, email) with another FaithTech service?
> 10. **Testing.** Is there a staging project or test account we could use?
>
> If none of this is practical soon, our fallback is PathCreators' own email magic-link accounts, linked to Pathfinder later. We'd rather share sign-in properly.
>
> Thanks,
> [name]

**What we need back:** willingness to be an OIDC provider (Q2) or issue a verifiable token (Q3), the user id and claims, redirect URIs, navigation link. → ADR-006.

### 3.4 Miro: a board per team, editable without accounts (E02.S4.T2 → ADR-007)

> **Read first (from E02.S4):** Pathfinder already creates a Miro board per team: its public bundle calls an edge function `create-miro-board` and shows a "Team Miro Board" panel. So a FaithTech Miro app and template probably already exist, and **reusing it is the cheapest option**. Ask the Pathfinder team (they may answer with §3.3) and FaithTech's Miro admin. Miro's Free plan allows only 3 editable boards. Miro lists a 30% non-profit discount. Details: `docs/adr/ADR-007-miro-boards.md`. A one-hour check on a test team settles the rest: copy a board, set it to "anyone with the link can edit", edit it in a private window, embed it.

**To:** FaithTech's Miro workspace admin, cc the Pathfinder lead (for Q3)
**Subject:** A Miro board per build-night team — can PathCreators reuse Pathfinder's setup?

> Hi [name],
>
> For FaithTech build nights we'd like every team to get its own Miro board, created automatically from a FaithTech template and embedded on the team's PathCreators page, without each participant needing a Miro account. We noticed Pathfinder already creates team boards, so we'd like to reuse what exists. Can you help with:
>
> 1. **Plan and owner.** Which Miro plan is FaithTech on, who owns the account, and who can install an app?
> 2. **Template.** Is the board embedded on the FaithTech website public and editable? Which board should be the team template?
> 3. **Pathfinder's integration.** Whose Miro account, app and token does Pathfinder's `create-miro-board` use? Which template and sharing level? May PathCreators reuse or call it?
> 4. **Editing without accounts.** On our plan, does "anyone with the link can edit" let people with no Miro account edit, including inside an embed? Is the organisation setting that blocks public sharing turned off?
> 5. **Limits.** Limits on boards, visitors and concurrent editors, and what happens to old boards after an event?
> 6. **API.** Does copying a board via the API work with our app token, where do copies land (team/project), and what's the real rate limit?
> 7. **Cost.** Do we qualify for Miro's non-profit pricing? If we must upgrade, which plan and how many seats?
> 8. **After the event.** How can we hand a board to the team: export, ownership transfer or a copy?
> 9. **Safety.** With anonymous editing on, can we stop people deleting boards or frames?
>
> If per-team boards need paid seats, our fallback is one shared board with a frame per team.
>
> Thanks,
> [name]

**What we need back:** plan and owner, whether we can reuse Pathfinder's `create-miro-board`, anonymous editing yes/no (incl. embed), limits/cost, handover. → ADR-007.

### 3.5 Code-signing certificates: request to order (E02.S4.T3)

**To:** the FaithTech admin who can buy on FaithTech's behalf and holds the legal-entity details
**Subject:** Please order Apple Developer (org) and Windows code-signing for the PathCreators installer — weeks of lead time

> Hi [name],
>
> PathCreators ships a small terminal app ("Creator") that build-night participants install on macOS, Windows and Linux. Without code signing, macOS Gatekeeper and Windows SmartScreen show scary warnings to exactly the beginners we're trying to help. Signing needs FaithTech to enrol as an organisation, and the lead time is **weeks**, so we're asking now.
>
> **Please:**
>
> 1. **Apple:** enrol FaithTech in the **Apple Developer Program as an organisation** (needs FaithTech's legal name and a **D-U-N-S number**; annual fee, about US$99). Then create a **Developer ID Application** certificate for notarisation. Apple offers fee waivers to eligible non-profits in some countries; worth asking.
> 2. **Windows:** choose one: (a) **Azure Trusted Signing / Artifact Signing** (Microsoft's managed service, a monthly fee, needs identity validation of the organisation), or (b) an **OV or EV code-signing certificate** from a CA (keys must live on a hardware token or cloud HSM). The PathCreators team recommends checking (a) first.
> 3. Tell us when each is ready. We'll explain how to hand the signing credentials over securely (they go into the CI secret store, never email).
>
> A step-by-step guide with costs and options is in `docs/vendor/code-signing.md` in the PathCreators repo. Until the certificates arrive, the pilot ships checksum-verified unsigned builds.
>
> Thanks,
> [name]

**Decisions the human must make first** (from `docs/vendor/code-signing.md` §0, branch `story/E02.S4-auth-miro-signing`):

1. Which **legal entity** signs? It must be a registered entity, not a brand name.
2. Who is the **Apple Account Holder**? They need legal authority to bind FaithTech, and a role mailbox on the FaithTech domain.
3. Apply for Apple's **non-profit fee waiver**, or pay US$99/year?
4. **Windows route:** Azure Artifact Signing (eligible countries only; needs a paid Azure subscription and a Microsoft Entra tenant; identity validation 1–30 business days) or an **OV certificate** from a CA (hardware token or the CA's cloud signing; valid at most 460 days). Recommendation: Artifact Signing or OV, not EV.
5. Does FaithTech already have a **D-U-N-S number**, an **Azure subscription** and an **Entra tenant**?
6. Approved **budget**, who **holds the credentials**, and who owns **renewals**?
7. Is the interim plan acceptable: **checksum-verified unsigned builds** for the pilot?

### 3.6 FaithTech brand review (H7, E03.S1.T2)

The brand discovery agent is preparing a ready-to-send review pack at `docs/brand/review-request.md` (official logo files, usage rights, token confirmation, lockup options). It lands with story E03.S1.

---

## 4. Recording answers

- Put each vendor reply (or a summary with the date and sender) in the matching ADR under `docs/adr/`, and change its status from *Proposed* to *Accepted* (or record the fallback).
- Tell the orchestrator when a secret has been placed in `./.secrets/`, by **file name only**.
- The questions in section 3 are refined as the research stories report back. Changelog:
  - 2026-11-28: §3.2 Mobbin rewritten after E02.S2 found that Mobbin's Terms forbid account sharing; it now asks for a licence/exception.
  - 2026-11-28: §3.3 Pathfinder rewritten after E02.S4 found Supabase email/password auth and no OIDC; §3.4 Miro now asks to reuse Pathfinder's existing `create-miro-board`; §3.5 lists the certificate decisions.
