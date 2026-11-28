# Brand review request: PathCreators × Pathfinder

> **For:** a FaithTech brand / communications contact
> **From:** the PathCreators delivery team
> **Story:** E03.S1.T2, "Review with FaithTech". **Status: awaiting FaithTech.**
> **Time needed:** about 30 minutes to read and tick, or a 30-minute call to walk through it.

---

**Subject:** PathCreators: please check our reading of the Pathfinder brand (logo files, colours, lockup)

Hello,

We are building **PathCreators**, a new Pathfinder service at `pathcreators.faithtech.com`. It gives FaithTech Create teams their build tools (an AI pair-builder called *Creator*, a code repository, hosting and design tools) in one evening, with no setup. We want it to look and sound like part of the Pathfinder family, so we studied the public Pathfinder sign-in screen and faithtech.com and wrote down what we found.

We'd be grateful if you could **confirm or correct** what we captured, **send official logo files**, tell us **what we're allowed to use**, and **pick a lockup**. The checklist at the end is all we need back. Tick, cross out, or reply in your own words.

What we captured (all public pages, no sign-in):

- Brand guide: [`pathfinder-brand-guide.md`](./pathfinder-brand-guide.md). Each finding cites its source.
- Design tokens: [`tokens.json`](./tokens.json) (colours, type, spacing, corners, shadows, for dark and light themes)
- Screenshots: [`screenshots/`](./screenshots/) · reference copies of logos: [`assets/`](./assets/)
- How we'll write for beginners: [`voice-and-copy.md`](./voice-and-copy.md)

Thank you,
The PathCreators team

---

## 1. Official logo files

We found only a **PNG** of the stacked FaithTech logo (served by Pathfinder) and the **cross mark as SVG** (from the faithtech.com header). We have no vector of the "FAITHTECH" wordmark and no rules for using it.

Please send, if they exist:

- [ ] FaithTech logo, **stacked** (mark above wordmark): SVG, dark and white/knockout versions
- [ ] FaithTech logo, **horizontal** (mark beside wordmark), if one exists: SVG
- [ ] FaithTech **mark only**: SVG, dark and white
- [ ] **Pathfinder** logo or wordmark, if it has one (the site uses the FaithTech logo plus the text "FaithTech Create Pathfinder")
- [ ] **Favicon / app icon**. We plan to reuse faithtech.com's orange tile icon (`assets/faithtech__Frame-106.png`) rather than Pathfinder's favicon, which crops off the wordmark.
- [ ] **Usage rules**: clear space, minimum size, colours the logo may appear in, and what not to do. Our guess (please correct): clear space = one "pixel block" of the mark; minimum height 24px.

## 2. Usage rights

- [ ] PathCreators may use the **FaithTech logo/mark** in its web app header, its sign-in page and its terminal app ("Creator").
- [ ] PathCreators may describe itself as **"a Pathfinder service"** and link back to Pathfinder.
- [ ] The name **"PathCreators"** is approved.
- [ ] **Fonts:** does FaithTech's licence for **Noi Grotesk** (Pathfinder's heading font) cover another FaithTech web app at `pathcreators.faithtech.com`? If not, we'll use **Plus Jakarta Sans**, the free fallback Pathfinder already lists, and Inter for body text (free).
- [ ] **Photos:** may we use the community photo on the Pathfinder sign-in page (`community-hack-nyc-hero`)? Is there a FaithTech photo library we can draw from? We won't use stock or AI-generated people.
- [ ] **Create Cycle diagram and phase colours** (Lament, Discern, Build, Steward) may be reused to mark phases in PathCreators.
- [ ] **Co-branding with Claude Code:** Creator's terminal banner must say "powered by Claude Code" (Anthropic's terms). Is FaithTech comfortable with that line next to the FaithTech mark?

## 3. Tokens to confirm

These are the values we read from Pathfinder's live stylesheet (`pathfinder.faithtech.com/assets/index-*.css`) and faithtech.com. Pathfinder's **dark theme is the default** and we plan to make it PathCreators' default too.

Mark each row ✓ (correct), ✗ (wrong, please give the right value) or ? (don't know / ask someone).

| ✓ / ✗ | Token | Value | Our reading |
| --- | --- | --- | --- |
| | Page background (dark / light) | `#000000` / `#FAFAFA` | Pathfinder `--background` |
| | Text (dark / light) | `#FFFFFF` / `#141414` | `--foreground` |
| | Card (dark / light) | `#141414` / `#FFFFFF` | `--card` |
| | **Button yellow** (both themes) | `#FFD900`, black text | `--accent`; close to faithtech.com "gold" `#FFD700` (green 217 vs 215). Which is canonical? |
| | **Link / highlight yellow** (dark) | `#FFF538` | `--primary`; close to faithtech.com yellow-100 `#FFF737` (green 245 vs 247, blue 56 vs 55). Which is canonical? |
| | **Link / highlight orange** (light) | `#EB6600` (focus ring), `#C75000` (link text) | `--primary`, `--primary-text`. Close to, but not the same as, FaithTech orange-200 `#F05228`. Intentional? |
| | Muted text (dark / light) | `#A3A3A3` / `#575757` | `--muted-foreground` |
| | Error (dark / light) | `#EF4343` / `#B81E1E` | `--destructive` |
| | FaithTech ink | `#16160C` | faithtech.com `--swatch--dark`, logo colour |
| | FaithTech blue / light blue | `#1D8FB9` / `#8ADFFF` | faithtech.com, Create page |
| | FaithTech lime "brand" swatch | `#C6FB50` | Declared as `--swatch--brand` but we didn't see it used. **Still current?** |
| | Create Cycle phase colours | Lament `#F9ED24` · Discern `#F05323` · Build `#2BA649` · Steward `#0D8FBB` | From the Create Cycle diagram |
| | Heading font | Noi Grotesk Medium (500) | Pathfinder `h1–h6` |
| | Body font | Inter | Pathfinder and faithtech.com |
| | Corner radius | 8px (inputs 6px) | `--radius` |
| | Icons | Lucide (outline) | Pathfinder bundle |

**Changes we propose for accessibility.** PathCreators must meet WCAG 2.1 AA, so a few values differ slightly from Pathfinder. Please confirm these are acceptable:

| ✓ / ✗ | Where | Pathfinder | PathCreators | Why |
| --- | --- | --- | --- | --- |
| | Light-theme link text and eyebrows | `#C75000` (links), `#EB6600` (eyebrows, link buttons) | `#A84300` | 4.40:1 / 3.13:1 → 5.80:1 contrast on the page, 4.94:1 on grey panels (AA needs 4.5:1) |
| | Light-theme focus ring | `#EB6600` | `#C75000` (your own link orange) | Must reach 3:1 on grey panels too (2.66:1 → 3.75:1) |
| | Form-field border, dark | white at 15% | `#7A7A7A` | Field edges must reach 3:1 (1.39:1 → 4.89:1; 3.62:1 on grey panels) |
| | Form-field border, light | black at 28% | `#808080` | 1.99:1 → 3.78:1 |
| | Text on red buttons, dark | white | black | 3.78:1 → 5.55:1 |
| | Logo on dark backgrounds | black logo (phone sign-in) | white logo | The black logo is invisible on black |
| | Success / warning / info (new) | n/a | green `#32A432` / orange `#FFB300` / blue `#8ADFFF` (darker variants on light) | Pathfinder has no status colours. Taken from the FaithTech palette. Orange is only used as a fill with dark text, never as text. |
| | Chart colours (new) | n/a | FaithTech yellow, blue, green, orange + grey (darker variants on light) | For progress charts. Each reaches 3:1. |

## 4. Lockup: please choose one

The working name in our plan is **"PathCreators · FaithTech"**. Here are three ways to set it. Each works on dark and light backgrounds. They are **drafts**: none of the endorsement wording or use of the FaithTech mark is agreed, and we ship only a plain "PathCreators" text wordmark until you choose. The sketches are set in the free Plus Jakarta Sans, not Noi Grotesk. Preview: [`screenshots/lockup-proposals-preview.png`](./screenshots/lockup-proposals-preview.png). Source SVGs: [`assets/lockup-proposals/`](./assets/lockup-proposals/).

![PathCreators lockup options A, B and C on dark and light backgrounds](./screenshots/lockup-proposals-preview.png)

```
A · Endorsed                       B · Pathfinder family             C · Inline header
[mark] | PathCreators              [↗ tile] FaithTech Create         PathCreators · [mark] FaithTech
       | A PATHFINDER SERVICE ·             Path Creators
       |   FAITHTECH                             ^^^^^^^^ highlight colour
```

- [ ] **A. Endorsed.** FaithTech mark, a thin rule, then "PathCreators" with "A Pathfinder service · FaithTech" underneath. Clearly FaithTech's. Best for the sign-in page and documents.
- [ ] **B. Pathfinder family.** The yellow arrow tile, a small "FaithTech Create" line, then "Path**Creators**" with the second word in the highlight colour. This mirrors Pathfinder's own "Create **Pathfinder**" title. The most "of a piece" with Pathfinder, but it doesn't use the FaithTech mark.
- [ ] **C. Inline header.** "PathCreators · [mark] FaithTech" on one line, compact enough for the app header (32px) and the terminal banner.
- [ ] Something else: ______________________

Our suggestion: **C in the app header and terminal, A on the sign-in page and documents.**

## 5. Other open questions

1. Should PathCreators offer the **light theme** at all, or stay dark like Pathfinder's default?
2. Is the **arrow tile** (↗ on yellow) a FaithTech brand motif we may use, or specific to faithtech.com?
3. **Terminal colours** for Creator: we plan yellow `#FFD900` for the banner frame and highlights, and plain default-terminal colours for everything else (so it stays readable on any terminal theme). OK?
4. **Tone:** we write for people who have never built software: plain words, purpose first, faith language where it fits naturally (see `voice-and-copy.md`). Is there FaithTech guidance on faith language in product UI, such as words to avoid or words you prefer?
5. Who at FaithTech should approve **future** brand questions?

---

## Reply checklist (copy, tick, send back)

```
PathCreators brand review: reply from: ____________   date: ________

[ ] 1. Logo files attached (or link): __________________________
[ ] 1. Logo usage rules attached / our clear-space guess is fine
[ ] 2. PathCreators may use the FaithTech logo/mark (web + terminal)
[ ] 2. "A Pathfinder service" wording and the name "PathCreators" approved
[ ] 2. Noi Grotesk licence covers PathCreators   /  [ ] use Plus Jakarta Sans instead
[ ] 2. Photos: may use ______________________  /  [ ] none, we'll supply later
[ ] 2. Create Cycle colours/diagram may be reused
[ ] 2. "powered by Claude Code" next to the FaithTech mark is OK
[ ] 3. Token table checked (corrections: ___________________________)
[ ] 3. Accessibility adjustments accepted
[ ] 4. Lockup choice:  A  /  B  /  C  /  A+C  /  other: __________
[ ] 5. Answers to open questions: ___________________________________
```

*When this comes back, the delivery team updates `tokens.json` (via `tools/build_tokens.py`), replaces the reference files in `assets/` with the official ones, records the decision in the brand guide, and closes E03.S1.T2.*
