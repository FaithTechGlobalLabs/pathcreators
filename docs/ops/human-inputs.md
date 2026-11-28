# Human inputs needed (H1–H9) and vendor email drafts

**Owner:** executor/orchestrator agent · **Last updated:** 2026-11-28 (owner decisions applied) · **Status:** H8 answered (the orchestrator reviews). The Anthropic, Mobbin and Pathfinder items are optional. The rest waits on a human.

This page is the single ask to a human. Nothing here has been sent: agents never contact vendors or external parties. A human answers sections 1 and 2, sends the drafts in section 3 from a FaithTech address, and records replies as described in section 4.

The build is not blocked on day one. Everything that doesn't need these inputs is already running (see [`status.md`](./status.md)).

> **Owner decisions, 2026-11-28 ([ADR-010](../adr/ADR-010-internal-use-upstreams-and-accounts.md)):** PathCreators is internal (the owner's own people, not distributed). Upstreams are an Anthropic API key pool plus other LLM server providers; **Claude subscription seats are removed for good**. The **shared Mobbin account** is approved. PathCreators has **its own sign-in** (ADR-006) and does not depend on Pathfinder auth. **The orchestrator reviews and merges stories (H8).** The Anthropic (§3.1), Mobbin (§3.2) and Pathfinder (§3.3) emails are now **optional** and block nothing.

---

## 1. Inputs H1–H9

Answer inline (edit this file or reply to the orchestrator). Secret values go **only** into `./.secrets/<name>` on the build machine, never in this file, a chat message or a commit.

| # | What we need | Needed by | What happens until then | Answer |
| --- | --- | --- | --- | --- |
| **H1** | Where the PathCreators repo lives (e.g. a FaithTech GitHub org repo) and push access for the agents (a deploy key, a bot account or a fine-grained token in `.secrets/`) | Merge queue, CI (E01.S2) | Work stays local on the build machine. The orchestrator is the merge queue. No pushes. | |
| **H2** | A **sandbox GitHub org** for spikes and staging, and permission to create a GitHub App in it | E02.S3, E07.S2 | Those stories wait | |
| **H3** | DigitalOcean account/team, a separate staging project, and an API token in `.secrets/digitalocean_token`. Confirm the staging spend ceiling you're comfortable with (estimate comes from E01.S2/E02.S3). | E01.S2, E02.S3 | Infra stories wait. The local stack still works. | |
| **H4** | DNS control for `pathcreators.faithtech.com` (D-13 default), or a staging domain we may use | E01.S2 (TLS) | Staging can't get a public URL and TLS | |
| **H5** | Anthropic Console org access for FaithTech, a **PathCreators workspace with a spend limit**, and one API key in `.secrets/anthropic_api_key`. Optionally, credentials for one cloud-Claude or other LLM server provider for the provider-pool run. | E02.S1.T3 real-provider run, then E06 | The spike runs against mock upstreams only. Real streaming/tool-use/failover is unproven. (Terms are settled by the owner: ADR-010.) | |
| **H6** | Who sends the Miro email (§3.4) and decides on code signing (§3.5). The Anthropic, Mobbin and Pathfinder emails are optional. | E02.S4.T2, E02.S4.T3 | Drafts below wait to be sent. Miro gates E08; certificates take weeks if they're wanted at all (§3.5, decision 0). | |
| **H7** | A FaithTech contact for brand assets (official logo files, usage rights, lockup approval) and for approving the FaithTech skill content | E03.S1.T2, E09.S2 | We build on the brand discovered from the public site. Approval waits. | |
| **H8** | Who reviews merges | Every story | — | **Answered 2026-11-28: the orchestrator.** Each story gets an independent review by a fresh subagent (diff + acceptance criteria + zones, not the builder's report), the real findings are fixed, then it merges. No human gate on merges. |
| **H9** | A Mobbin **Team or Enterprise** plan and a workspace API key in `.secrets/mobbin_api_key` (costs money: owner's call) | E02.S2.T2 live call, E10.S1 | The design gateway is built and tested against a fake Mobbin backend. | |

### Looking at a merged story (optional)

Stories now merge without a human gate. To look at what landed, while there is no remote:

```sh
cd /home/bisharah/ITC/faithtech/pathfinder-hackathon-management
git log --oneline --grep '^feat('      # one squash commit per story
git show <commit>                      # the change
```

Each story's review findings and how they were handled are summarised in [`status.md`](./status.md).

---

## 2. Decisions taken on defaults (no action needed unless you disagree)

Per implementation-plan §12, open decisions use their default until someone says otherwise:

| Decision | Default in use |
| --- | --- |
| D-01 upstream mix | **Decided by the owner (ADR-010):** tier 1 Anthropic API key pool; tier 2 cloud Claude and other LLM server providers (each enabled per event after the GW-15 capability test). Subscription seats removed. |
| D-02 Mobbin | Shared org account (owner decision, ADR-010); builders via MCP only |
| D-03 Miro | Board per team |
| D-04 scale | Medium: 50 teams × 6 |
| D-13 domain | `pathcreators.faithtech.com` |
| D-15 Creator name | "Creator" / `creator`, described as "runs Claude Code" (not "powered by") per Anthropic's naming rule |

---

## 3. Drafts to send

Send from a FaithTech address. Replace `[brackets]`. Each draft lists what we need back, so the reply can go straight into the ADR.

### 3.1 Anthropic: an agreement for FaithTech-funded Claude Code at events (E02.S1.T1 → ADR-001) — **optional**

> **Optional since 2026-11-28.** The owner decided PathCreators is internal and accepted the terms risk (ADR-010). Send this only if you want Anthropic's written view or non-profit credits. Nothing waits on it. If you do send it, drop every mention of subscription seats and describe the users as the owner's own people.

> **Read first (from E02.S1, quote verified by the orchestrator on 2026-11-28):** Anthropic's Claude Code *Legal and compliance* page (https://code.claude.com/docs/en/legal-and-compliance), under "Can customers offer Claude Code in their products?", says: *"Unless we've mutually agreed otherwise … Customers may not pay for, resell, or intermediate Claude usage on their end users' behalf. Each end user must authenticate with their own Anthropic API key, Claude subscription plan credentials, or 3P inference provider credential (Amazon Bedrock, Google Cloud's Agent Platform, Microsoft Foundry). That usage is billed directly to the end user."* There is a carve-out for keys used by "the customer's own authorized users", billed to the key owner and "not resold or intermediated".
>
> **What this means:** PathCreators' core model (FaithTech pays, builders bring nothing, M-3 = 0) is **not allowed by default**, through API keys **or** Bedrock/Vertex. It needs a **mutual agreement with Anthropic**, or Anthropic confirming in writing that registered event participants count as FaithTech's "own authorized users". The same section also says: the binary must run unmodified; Creator may not remove, disable or restrict Claude Code's built-in sign-in methods; and we may say a product "runs Claude Code", but not use the name in a way that suggests Anthropic built or endorses it ("powered by Claude Code" should become "runs Claude Code"). Full analysis: `docs/adr/ADR-001-upstream-mix.md` on branch `story/E02.S1-claude-gateway-spikes`.
>
> **This is the single biggest risk to the plan.** E06 (critical path) and M0 depend on the answer. Please send this first and ask for a call.

**To:** Anthropic sales / partnerships (https://www.anthropic.com/contact-sales); mention we're a non-profit and ask for someone who can discuss a custom agreement
**Subject:** FaithTech (non-profit): agreement to provide Claude Code to volunteer build-night participants

> Hello,
>
> I'm [name], [role] at FaithTech, a non-profit community of Christian technologists. We run build nights ("Create" events) where small volunteer teams, many of them first-time builders, build a working app in a day or a weekend. We'd like every builder to use **Claude Code on their own laptop, paid for by FaithTech**, so that no participant needs their own Claude account or payment method.
>
> **How it would work.** Each builder installs the official, unmodified Claude Code. A small FaithTech launcher sets `ANTHROPIC_BASE_URL` to a FaithTech-run gateway and supplies a short-lived, per-builder token through `apiKeyHelper`. The gateway authenticates each builder individually, checks that their team is approved and the event is live, applies per-team spend limits, and forwards the request using FaithTech's own API credentials, which never leave our servers. We log usage metadata per builder (not prompts or responses), can suspend anyone instantly, and cut all access when the event ends. Expected scale: up to ~50 teams × 6 builders (~300 people) per event, up to two overlapping events, several events a year. Nothing is resold: participants pay nothing, and FaithTech pays Anthropic.
>
> We've read the Claude Code *Legal and compliance* page. As we understand it, paying for or intermediating Claude usage on end users' behalf isn't allowed "unless we've mutually agreed otherwise", with a carve-out for a customer's "own authorized users". So:
>
> 1. **Authorized users.** Would registered, individually identified event participants, invited and managed by FaithTech for a time-boxed event, count as FaithTech's "own authorized users" under that carve-out, with usage billed to FaithTech's key and not resold?
> 2. **Agreement.** If not, would Anthropic agree to this use under a mutual agreement (an Enterprise agreement, an addendum, a non-profit or education programme)? What would the process, terms and lead time be?
> 3. **Cloud providers.** Does the same answer apply if FaithTech serves Claude through its own Amazon Bedrock or Google Cloud account?
> 4. **Subscriptions.** We assume Claude subscription seats can never be pooled or shared for this. Is there any per-participant seat option suited to time-boxed events?
> 5. **Gateway requirements.** What would you require of our gateway: per-user identification, rate limiting, abuse handling, data retention, Zero Data Retention eligibility, end-user notices (age, acceptable use)?
> 6. **Capacity.** Which tier and rate limits would a new organisation get for ~300 concurrent Claude Code users in bursts? Should we use several keys in one workspace, or request a limit increase ahead of each event?
> 7. **Credits.** Do you have non-profit, education or event credit programmes we could apply for?
> 8. **Naming.** Our launcher is called "Creator" and would say it "runs Claude Code", with no Anthropic logos. Is that acceptable, or do you need to approve the wording?
> 9. **Other models.** Your docs say routing Claude Code to non-Claude models through a gateway isn't supported. Is that "unsupported" or "not permitted"? We'd keep it off by default either way.
> 10. **Console setup.** Is one FaithTech Console organisation with a dedicated PathCreators workspace, a spend limit and several keys the right setup?
>
> We'd really value a call. This decides whether we can offer Claude Code to our community at all, and we want to do it within your terms.
>
> Thank you,
> [name], [title], FaithTech · [email] · [phone]

**What we need back:** a written answer to Q1, or an agreement under Q2 (this is the go/no-go for E06); the Bedrock/Vertex answer (Q3); gateway requirements; rate limits; credits; naming approval. → ADR-001, ADR-009, M0 (E02.S5).

**If Anthropic says no:** the fallback is that each builder signs in to Claude Code with their own account or key (which breaks success metric M-3 and much of E06's gateway, quota and metering scope), or FaithTech negotiates later. That would be an M0 re-plan, not something the orchestrator can decide.

### 3.2 Mobbin: one organisation account distributed through a gateway (E02.S2.T1 → ADR-003) — **optional**

> **Optional since 2026-11-28.** The owner approved the shared account for internal use (ADR-010, recorded in ADR-003). Send this only for limits/caching detail or a discount. Nothing waits on it.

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

### 3.3 Pathfinder team: sign-in for PathCreators (E02.S4.T1 → ADR-006) — **no longer needed for sign-in**

> **Superseded 2026-11-28.** PathCreators has its own accounts and sign-in (ADR-006, owner decision). The only thing still worth asking the Pathfinder team is a navigation link to PathCreators, which is optional. The draft below is kept for the record.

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

> **Read first (from E02.S4):** Pathfinder already creates a Miro board per team: its public bundle calls an edge function `create-miro-board` and shows a "Team Miro Board" panel. So a FaithTech Miro app and template probably already exist, and **reusing it is the cheapest option**. **Update 2026-11-28:** to stay independent of Pathfinder (as with sign-in), PathCreators plans its **own** Miro app and template (ADR-007); drop Q3 below unless the admin wants to share Pathfinder's template board. Miro's Free plan allows only 3 editable boards. Miro lists a 30% non-profit discount. Details: `docs/adr/ADR-007-miro-boards.md`. A one-hour check on a test team settles the rest: copy a board, set it to "anyone with the link can edit", edit it in a private window, embed it.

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

**Decisions the human must make first** (from `docs/vendor/code-signing.md`):

0. **Are certificates still wanted?** PathCreators is now internal (ADR-010). Gatekeeper and SmartScreen act on downloads marked as coming from the internet; a checksum-verified scripted install may avoid most warnings for the owner's own people. Decide this before anyone starts D-U-N-S or identity validation. The guide lists the trade-offs.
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
  - 2026-11-28 (owner decisions): H8 answered (the orchestrator reviews); H9 (Mobbin plan + key) added; §3.1–§3.3 optional or superseded (ADR-010, ADR-006); §3.4 plans PathCreators' own Miro app; §3.5 adds decision 0 (are certificates still needed for an internal tool?).
  - 2026-11-28: §3.2 Mobbin rewritten after E02.S2 found that Mobbin's Terms forbid account sharing; it now asks for a licence/exception.
  - 2026-11-28: §3.3 Pathfinder rewritten after E02.S4 found Supabase email/password auth and no OIDC; §3.4 Miro now asks to reuse Pathfinder's existing `create-miro-board`; §3.5 lists the certificate decisions.
  - 2026-11-28: §3.1 Anthropic rewritten as a request for an agreement, after E02.S1 found that Claude Code's terms forbid paying for or intermediating end users' usage unless Anthropic agrees otherwise.
