# E03 — Looks and sounds like Pathfinder

| | |
| --- | --- |
| **Outcome** | PathCreators is recognisably part of the Pathfinder ecosystem: a documented brand, tokens, a themed component library, a branded shell and a voice guide for beginners. |
| **Why in this order** | Every user-facing story after this builds screens. Branding first means no screen is restyled later. |
| **Requirements** | NFR-08, NFR-10, TBX-03 |
| **Depends on** | E01.S1 |
| **Size** | 2 stories · 6 tasks · 8 ideal days |
| **Sprints** | S0, S1 |

## The running story

> A participant opens staging and sees a PathCreators page in Pathfinder's colours, type and logo lockup, with a link back to Pathfinder. It works on a phone and passes an accessibility scan. Every later screen is assembled from the same components.

Each story below is a vertical slice that runs on staging and is demoed at the sprint review. Its tasks are listed in build order.
**Depends on** lists what must be merged before an agent may start the story. **Zones** lists the shared code areas it writes; two stories sharing a zone never run at the same time (see [`../dependencies.md`](../dependencies.md)).

Task status: `[ ]` to do · `[~]` in progress · `[x]` done. Then run `python3 docs/plan/tools/update_progress.py`.

### E03.S1 — We know Pathfinder's brand

> **As a** delivery team, **I want** Pathfinder's branding guidelines captured as a guide and design tokens, **so that** everything we build looks and sounds like the ecosystem.

**Sprint:** S0 · **Delivers:** NFR-10 (inputs), TBX-03 (voice) · **Estimate:** 2.5d

**Depends on:** E01.S1.T1 · **Zones:** docs-brand

**Acceptance criteria**

- `docs/brand/pathfinder-brand-guide.md`, `docs/brand/tokens.json`, `docs/brand/assets/` and `docs/brand/screenshots/` exist
- Each finding cites its source URL and a confidence note
- FaithTech has confirmed the tokens, supplied official logo files and usage rights, and agreed the PathCreators lockup
- A voice & copy guide for new builders exists

**Demo:** Walk through the brand guide next to the live Pathfinder site.

**Tasks**

- [x] **E03.S1.T1** **Pathfinder branding guides discovery (agent task):** an agent fetches pathfinder.faithtech.com (and faithtech.com) and collects the branding guidelines · 1d · deps: —
  - **Use a real browser** (e.g. Claude in Chrome / Playwright): the site is client-rendered, and a plain HTTP fetch returns only the title "FaithTech Create Pathfinder".
  - Collect: logo files and variants, colour palette (CSS variables / computed styles), typography (families, weights, scale), spacing, radius, shadows, iconography, imagery style, tone of voice with copy samples, screenshots of key screens and components.
  - Also check for a published FaithTech brand/press kit and the CSS/JS bundles for theme variables.
  - Public pages only: no logins, no form submissions.
  - Output: `docs/brand/pathfinder-brand-guide.md` (each finding with source URL + confidence), `docs/brand/tokens.json`, `docs/brand/assets/`, `docs/brand/screenshots/`.
- [x] **E03.S1.T2** Review with FaithTech: official logo files and usage rights, confirm or correct the tokens, agree the lockup ("PathCreators · FaithTech") · 0.5d · deps: E03.S1.T1
- [x] **E03.S1.T3** Voice & copy guide for new builders (plain language, purpose framing, error-message patterns) for web and CLI · 1d · deps: E03.S1.T1

### E03.S2 — A participant sees a branded, accessible PathCreators shell

> **As a** participant, **I want** PathCreators to look like Pathfinder and work on any device, **so that** I trust it and know where I am.

**Sprint:** S1 · **Delivers:** NFR-10, D-13 · **Estimate:** 5.5d

**Depends on:** E01.S1, E03.S1.T1, E03.S1.T3 · **Zones:** fe-shell, fe-components

**Acceptance criteria**

- The Tailwind theme and CSS variables come only from `tokens.json`
- The component library covers buttons, inputs, forms, cards, badges, progress, tables, checklist, alerts, empty states and dialogs
- The app shell has the lockup, a Pathfinder link, a responsive layout, skip links and focus styles
- The palette passes WCAG 2.1 AA contrast and an axe scan shows no violations

**Demo:** Staging shell on desktop and phone, then an axe report.

**Tasks**

- [~] **E03.S2.T1** Tokens → Tailwind theme + CSS variables (light/dark), fonts, favicon · 1d · deps: —
- [ ] **E03.S2.T2** Themed component library (shadcn/ui) with a component gallery page · 3d · deps: E03.S2.T1
- [ ] **E03.S2.T3** App shell: header with Pathfinder link + lockup, responsive layout, skip links, focus styles; axe check in CI · 1.5d · deps: E03.S2.T2
