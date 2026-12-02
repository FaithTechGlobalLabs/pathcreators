# Pathfinder brand guide (captured for PathCreators)

> **Status:** captured 2026-11-28 from the live public sites. Awaiting FaithTech confirmation (E03.S1.T2, see [`review-request.md`](./review-request.md)). Until FaithTech signs off, treat every value here as *our reading* of the brand, not an official FaithTech guideline.
>
> **Story:** E03.S1, "We know Pathfinder's brand". Feeds E03.S2 (tokens → Tailwind theme, component library, app shell) and the voice guide [`voice-and-copy.md`](./voice-and-copy.md).

## How to read this guide

Every finding cites its **source** and a **confidence** level:

| Confidence | Meaning |
| --- | --- |
| **high** | Read directly from a CSS custom property, stylesheet rule, JS bundle string or asset file. |
| **medium** | Measured from a computed style in a real browser, or read off a screenshot. |
| **low** | Inferred or proposed by us. Not in Pathfinder. Needs FaithTech sign-off. |

**Sources used** (short names used in the tables below):

| Short name | URL | What it is |
| --- | --- | --- |
| `PF-auth` | https://pathfinder.faithtech.com/auth | Pathfinder sign-in / sign-up screen. This is the only public screen; everything else redirects here. |
| `PF-reset` | https://pathfinder.faithtech.com/forgot-password | Password-reset screen (public). |
| `PF-404` | https://pathfinder.faithtech.com/this-page-does-not-exist | Not-found screen (public). |
| `PF-CSS` | https://pathfinder.faithtech.com/assets/index-lDQctHNh.css | Pathfinder's compiled Tailwind stylesheet: theme variables, fonts, utilities. |
| `PF-JS` | https://pathfinder.faithtech.com/assets/index-DnrKP8DP.js | Pathfinder's public JS bundle: component recipes, the English UI copy (i18next), routes, theme config. |
| `PF-cycle` | https://pathfinder.faithtech.com/assets/Create_Cycle-BXjWdjWQ.svg | The Create Cycle illustration from the dashboard (light variant: `Create_Cycle_light-BRj99zuB.svg`). |
| `FT-home` | https://www.faithtech.com/ | FaithTech homepage. |
| `FT-create` | https://www.faithtech.com/create | FaithTech Create programme page. It names Pathfinder as the tool behind Create. |
| `FT-about` | https://www.faithtech.com/about | About page. We use its organisational copy and layout only: staff bios are not quoted, and the screenshot is cropped above the "Meet our team" grid so no staff headshots or job titles are stored. |
| `FT-styles` | https://www.faithtech.com/admin/styles | faithtech.com's Webflow style-guide page. It loads without sign-in and is listed in the sitemap, but it sits under `/admin/`, so it may not be meant to be public. **Confirm with FaithTech (T2) that we may cite it** before quoting it outside this team. |
| `FT-CSS` | https://cdn.prod.website-files.com/68cae626f11482f01718b55c/css/faithtech-v2.webflow.shared.3f1ea8d5c.css | faithtech.com's stylesheet: brand swatches, type scale, fonts. |

The bundle file names are content hashes, so they change whenever Pathfinder redeploys. [`tools/capture.py`](./tools/capture.py) finds the current names again.

**How this was captured.** Headless Chromium (Playwright) was used because Pathfinder is a client-rendered React app: a plain HTTP fetch returns only the title. We visited public pages only, with no sign-in, no form submission and no account. On the sign-in screen we only toggled to the sign-up view, opened the language menu and moved keyboard focus. Both robots.txt files allow these paths. Re-run:

```bash
uv run --with playwright==1.65.2 playwright install chromium              # once: Chromium rev 1255 (159.0.8154.6)
uv run --with playwright==1.65.2 python docs/brand/tools/capture.py       # screenshots, assets, raw JSON dump (temp dir)
uv run --with pillow==11.0.0 python docs/brand/tools/redact_people.py     # blur people; always run before committing
python3 docs/brand/tools/build_tokens.py                                  # tokens.json + tokens.css + WCAG report
python3 docs/brand/tools/build_tokens.py --check                          # CI: fails on stale files or any AA failure
uv run --with playwright==1.65.2 python docs/brand/tools/render_lockups.py  # DRAFT lockup sketches for T2
```

Playwright is pinned so a re-run renders with the same browser build. All scripts resolve paths from their own location, so they work from any directory; a relative `--out` is relative to the repo root.

**Published brand kit?** None found. We checked `faithtech.com/brand`, `/brand-guidelines`, `/press`, `/press-kit`, `/media`, `/media-kit`, `/brandkit` and `/logos` (all 404) and searched the sitemap (480 URLs) for brand, press, kit, logo and guideline pages. The closest thing is the Webflow style-guide page `FT-styles`. Official logo files and usage rules must come from FaithTech (T2).

---

## 1. At a glance

Pathfinder looks like this: **a black canvas with signal yellow, a geometric grotesk for headings and Inter for everything else, square-ish 8px corners, flat surfaces with borders instead of shadows, and a pixel-cross FaithTech mark.** It has a light theme too, but dark is the default.

| | Dark (default) | Light | Source · confidence |
| --- | --- | --- | --- |
| Page background | `#000000` | `#FAFAFA` | `PF-CSS` `--background` · high |
| Text | `#FFFFFF` | `#141414` | `PF-CSS` `--foreground` · high |
| Card / popover | `#141414` | `#FFFFFF` | `PF-CSS` `--card` · high |
| **Call-to-action fill** (buttons, hero panels) | `#FFD900` with black text | `#FFD900` with `#0D0D0D` text | `PF-CSS` `--accent`; `PF-JS` Button `default: "bg-accent …"` · high |
| **Primary** (links, eyebrows, focus ring, "current") | `#FFF538` | `#EB6600` (orange). Fails AA as text, so PathCreators uses `link` `#A84300` for text and `ring` `#C75000` for focus in light (§12) | `PF-CSS` `--primary` · high |
| Muted text | `#A3A3A3` | `#575757` | `PF-CSS` `--muted-foreground` · high |
| Display font | Noi Grotesk Medium (500), fallback Plus Jakarta Sans | same | `PF-CSS` `h1…h6 {font-family: Noi Grotesk,…}`; `PF-JS` `@font-face 'Noi Grotesk' 500` · high |
| Body font | Inter Variable (100–900) | same | `PF-CSS` `body {font-family: Inter Variable,…}` · high |
| Corner radius | `8px` (`--radius`), inputs 6px | same | `PF-CSS` · high |
| Icon set | Lucide (`lucide-react` 0.462.0) | same | `PF-JS` licence header; `svg.lucide-*` in DOM · high |

The machine-readable version is [`tokens.json`](./tokens.json). It contains the raw captured values under `source.*` and a ready-to-use semantic theme for PathCreators under `color.dark` and `color.light`. [`tokens.css`](./tokens.css) is the same theme as shadcn/ui CSS variables (§4.5). Both are generated by `tools/build_tokens.py`; never edit them by hand.

---

## 2. The ecosystem we are joining

| Finding | Source · confidence |
| --- | --- |
| Pathfinder is called **"FaithTech Create Pathfinder"** (page title, sign-in hero). Inside the app the short brand string is **"Create Pathfinder"**. | `PF-auth` `<title>`; `PF-JS` `brand:"Create Pathfinder"` · high |
| It supports **FaithTech Create**, an "8-week program to build technology that redemptively changes the world". faithtech.com says Create "is backed by the Pathfinder tool which will guide you through each step of the process". | `PF-reset` tagline; `FT-create` · high |
| Tech stack: React + Vite SPA built with Lovable, **Tailwind CSS + shadcn/ui (Radix)**, Lucide icons, next-themes, i18next, Supabase auth, Sanity CMS for module content, Airtable sync. This is the stack E03.S2 plans to use, so Pathfinder's theme variables map 1:1 onto our shadcn theme. | `PF-auth` `<meta name="author" content="Lovable">`; `PF-JS` licence headers and strings · high |
| **Themes:** dark is the default (`defaultTheme:"dark"`, `enableSystem:false`). The user can switch to light, and the choice is saved in `localStorage["faithtech-pathfinder-theme"]` as a class on `<html>`. | `PF-JS` ThemeProvider props · high |
| **Languages:** English, Português, Français, Türkçe (switcher on the sign-in screen). | `PF-JS` `tR=[{code:"en"…},{code:"pt"…},{code:"fr"…},{code:"tr"…}]`; `component-language-menu-dark.png` · high |
| Pathfinder's method is the **Create Cycle (the "4D" cycle)**: Lament → Discern → Build → Steward. Each phase has its own colour and icon (§5.4). | `PF-cycle`; `FT-create` · high |
| faithtech.com uses a related but separate visual system: Webflow, white and warm-grey canvas, ink `#16160C`, yellow, blue and orange blocks, Noi Grotesk + Inter + Avril. Pathfinder is the darker, product-UI version of the same family. | `FT-CSS`; `faithtech-home-desktop.jpg` · high |

---

## 3. Logo and marks

| Asset | File in `assets/` | As served from | Notes · confidence |
| --- | --- | --- | --- |
| **FaithTech logo, stacked** (pixel-cross mark above a monospaced "FAITHTECH" wordmark) | `pathfinder__faithtech-logo-CumjOuzn.png` (568×672 PNG, ink `#16160C`, transparent) | `https://pathfinder.faithtech.com/assets/faithtech-logo-CumjOuzn.png` | The only logo Pathfinder uses. Raster only: **we have no vector of the wordmark.** · high |
| **FaithTech mark** (cross only, vector) | `faithtech__mark-inline.svg` (viewBox 33×48, `fill="currentColor"`) | Inline SVG in the faithtech.com header link | Extracted from the DOM, with a dangling `clip-path` reference removed. Recolours with CSS `color`. · high |
| **Favicon, faithtech.com** (black mark on orange `#FFB300` rounded tile) | `faithtech__Frame-106.png` (256²), `faithtech__Frame-106-1.png` (32²) | `cdn.prod.website-files.com/…/Frame 106.png` (apple-touch-icon / shortcut icon) | · high |
| **Favicon, Pathfinder** | `pathfinder__favicon.ico` (256²) | `https://pathfinder.faithtech.com/favicon.ico` | The stacked logo cropped into a square, so the wordmark is cut off at the bottom. **Don't copy this.** Prefer the faithtech.com tile icon. · high |
| **Arrow tile** (black ↗ arrow on yellow `#FFF737`, rounded square) | `pathfinder__faithtech-tile-arrow-DTe2o7nj.png` (233²) | `https://pathfinder.faithtech.com/assets/faithtech-tile-arrow-DTe2o7nj.png` | Brand motif. Sits top-right of the dashboard hero; faithtech.com uses it on CTA panels (↘ / ↗). · high |
| **Social preview** | `pathfinder__pathfinder-social-preview.jpg` (1200×630) | `og:image` on `PF-auth` | It is a screenshot of the sign-in screen. The event photo in our copy is blurred so attendees cannot be identified (`tools/redact_people.py`). · high |

**How Pathfinder uses the logo** (`PF-JS`, `PF-auth`; high):

- In the yellow hero panel the logo sits **top-left** at `h-12` (48px) with `brightness-0`, so it renders pure black on yellow.
- In the phone layout the panel is hidden, and the logo shows at `h-8` (32px) **above the page title, black on the black background**. That makes it effectively invisible (contrast 1.15:1; see `pathfinder-signin-dark-phone.jpg`). **PathCreators must use a white or knockout logo on dark backgrounds.**
- The mark is never recoloured in brand colours on the pages we captured. It is always ink or black, or white on faithtech.com's dark hero.

**Clear space and minimum size:** not published. *Proposal (low):* clear space = the width of one "pixel" block of the mark (about 1/4 of mark width) on all sides; minimum mark height 24px on screen, 16px for favicon use. To confirm in T2.

**Lockup for PathCreators:** not decided. Three **unapproved draft** sketches are in [`assets/lockup-proposals/`](./assets/lockup-proposals/) (`DRAFT-*.svg`, each with a visible DRAFT label) with a preview at `screenshots/lockup-proposals-preview.png`. FaithTech chooses one, or none, in [`review-request.md`](./review-request.md). The endorsement lines in them ("A PATHFINDER SERVICE · FAITHTECH", "FaithTech Create") are our wording, not FaithTech's.

> **Instruction for E03.S2 (app shell):** until FaithTech approves a lockup and supplies logo files (E03.S1.T2), the header ships a **neutral text wordmark, "PathCreators"**, set in `typography.fontFamily.display` at weight 500 in `foreground`, and **no FaithTech or Pathfinder logo or lockup**. The "Pathfinder" link in the header is a plain text link ("Back to Pathfinder"), not a logo. Swapping in the approved lockup later is a one-component change.

> **Usage rights: unconfirmed.** All files in `assets/` were downloaded from public URLs for reference only. We may not ship them until FaithTech supplies official files and confirms usage (T2). See [`assets/README.md`](./assets/README.md).

---

## 4. Colour

### 4.1 Pathfinder theme variables (dark is the default)

From `PF-CSS` (`:root{…}` for dark, `.light{…}` for light). In the source they are HSL triplets for shadcn/ui; hex is computed here. Confidence: **high** for all rows.

| Variable | Dark | Light | Where Pathfinder uses it |
| --- | --- | --- | --- |
| `--background` | `#000000` (0 0% 0%) | `#FAFAFA` (0 0% 98%) | Page canvas, inputs, outline buttons |
| `--foreground` | `#FFFFFF` | `#141414` (0 0% 8%) | Body text, headings |
| `--card` / `--popover` | `#141414` (0 0% 8%) | `#FFFFFF` | Cards, menus, dialogs |
| `--primary` | `#FFF538` (57 100% 61%) | `#EB6600` (26 100% 46%) | Text links, eyebrows (`text-primary`), focus `--ring`, the "current module" stat cell, `<span>Pathfinder</span>` in the hero title. In light, `#EB6600` as text fails AA (A2): PathCreators moves text to `link` and the ring to `ring` |
| `--primary-foreground` | `#000000` | `#000000` | Text on primary |
| `--primary-text` | n/a | `#C75000` (24 100% 39%) | Light theme only: text links (computed colour of "Forgot password?" in light) |
| `--accent` | `#FFD900` (51 100% 50%) | `#FFD900` | **Default button fill**, the sign-in hero panel, the progress card |
| `--accent-foreground` | `#000000` | `#0D0D0D` (0 0% 5%) | Text on accent |
| `--secondary` | `#242424` (0 0% 14%) | `#E8E8E8` (0 0% 91%) | Secondary buttons, progress track |
| `--muted` | `#242424` | `#EDEDED` (0 0% 93%) | Muted surfaces, 404 background |
| `--muted-foreground` | `#A3A3A3` (0 0% 64%) | `#575757` (0 0% 34%) | Subtitles, helper text, placeholders |
| `--destructive` | `#EF4343` (0 84% 60%) | `#B81E1E` (0 72% 42%) | Errors, delete |
| `--destructive-foreground` | `#FFFFFF` | `#FFFFFF` | Text on destructive |
| `--border` / `--input` | white @ 15% | black @ 24% / 28% | Card borders, dividers, form-field borders |
| `--ring` | `#FFF538` | `#EB6600` | Focus ring |
| `--sidebar-background` | `#0A0A0A` (0 0% 4%) | `#F5F5F5` | App sidebar |
| `--grid-dot` | white @ 22% | black @ 20% | `.technical-grid`: a fixed page backdrop of 2px dots on a 48px grid |

**Measured on the page** (`PF-auth`, computed style; medium): `body` = `rgb(0,0,0)` / `rgb(255,255,255)`; Sign In button = `rgb(255,217,0)` fill with `rgb(0,0,0)` text, 44px high, 8px radius; "Forgot password?" = `rgb(255,245,56)` (dark) and `rgb(199,80,0)` (light), 12px/500. The painted-area palette of the dark sign-in screen is black (≈1.4M px²), the hero photo under a 40% white veil (blurred in our screenshots), and yellow `#FFD900` (≈170k px²).

**What to take from this:**

1. **Two yellows, two jobs.** The warmer `#FFD900` (*accent*) is the yellow you press: buttons and big feature panels. The greener `#FFF538` (*primary*, dark theme) is the yellow you read: links, eyebrows, focus rings and highlighted words. In light theme the "read" colour becomes orange.
2. Pathfinder's shadcn **Button default variant is `bg-accent`**, not `bg-primary`. If PathCreators uses stock shadcn, the main button would turn `#FFF538` instead of `#FFD900`. E03.S2 should copy Pathfinder's override.
3. Colour comes in **solid blocks**, such as a full-height yellow panel or a yellow card with black text, rather than gradients. One gradient exists (`md:from-primary via-primary/85 to-primary/35`) but it is rare.

### 4.2 FaithTech brand palette (faithtech.com)

From `FT-CSS` `:root` (Webflow variables). Confidence: **high**. The area figures are measured from computed styles on `FT-home`, `FT-create` and `FT-about` (medium).

| Token (Webflow name) | Hex | Seen as |
| --- | --- | --- |
| `--swatch--dark` | `#16160C` | Body text, logo ink, dark sections (the largest painted area on home and about) |
| `--swatch--light` | `#FFFFFF` | Canvas |
| `--brand--grey-100` | `#F5F0F0` | Warm off-white section and card background (second largest area) |
| `--brand--grey-200` / `-300` / `-400` / `-500` | `#E9E7E4` / `#E4E0D8` / `#CDCDCD` / `#C6C5BB` | Primary button background (`grey-300`), nav pill (`grey-300` @ 48%) |
| `--brand--yellow-100` | `#FFF737` | "Get involved" CTA panel, arrow tile. Close to Pathfinder's dark `--primary` `#FFF538` but not equal: green 247 vs 245, blue 55 vs 56 (red equal). Pathfinder's HSL `57 100% 61%` converts exactly to `#FFF538`, so the difference is not rounding. |
| `--brand--yellow-200` | `#FFD700` (CSS `gold`) | "Join our global community" panel. Close to Pathfinder's `--accent` `#FFD900` but not equal: green 215 vs 217 (red and blue equal). |
| `--brand--orange-100` | `#FFB300` | Favicon tile |
| `--brand--orange-200` | `#F05228` | Accents. Matches the Create Cycle "Discern" orange. |
| `--brand--blue-100` | `#8ADFFF` | Icon tiles on `/create` |
| `--brand--blue-200` | `#1D8FB9` | `/create` hero block, "Create" tags |
| `--brand--green-100` / `-200` | `#BAE386` / `#32A432` | Accents |
| `--swatch--brand` | `#C6FB50` (lime) | Declared as "brand" but not prominent on the pages captured. **Ask FaithTech** whether it is current. |

So Pathfinder's two yellows look like faithtech.com's yellow-100 and yellow-200, off by at most 2 in one or two channels (indistinguishable on screen; the contrast ratio between each pair is 1.01:1). That they are *meant* to be the same colours is our inference (medium). We ask FaithTech which value is canonical (T2). Its light-theme orange `#EB6600` is close to, but not the same as, FaithTech orange-200 `#F05228` (medium). We flag this for T2.

### 4.3 Status colours (not in Pathfinder)

Pathfinder defines only `destructive`. PathCreators needs success, warning and info for things like team readiness (✓ / ! / ✕ in the pitch). *Proposed (low)*, all drawn from the FaithTech palette and checked for AA. Each has a `-foreground` token for text on its fill. **`warning` is never used as a text colour, in either theme** (A11): use the fill with `warning-foreground`, or a warning icon next to `foreground` text.

<!-- generated:status-colours:start (tools/build_tokens.py; do not edit by hand) -->
| Role | Dark | Light |
| --- | --- | --- |
| success | `#32A432` (green-200); as text 6.49:1 on background · fill with `#000000` text 6.49:1 | `#1F7A1F` (darkened green-200); as text 5.21:1 on background · fill with `#FFFFFF` text 5.44:1 |
| warning | `#FFB300` (orange-100). **Fill only**, with `#000000` text 11.70:1; never `text-warning` | `#FFB300` **fill only**, with `#0D0D0D` text 10.83:1. As text it would be 1.72:1 (A11) |
| info | `#8ADFFF` (blue-100); as text 14.08:1 on background · fill with `#000000` text 14.08:1 | `#16708F` (darkened blue-200); as text 5.37:1 on background · fill with `#FFFFFF` text 5.60:1 |
| error | `#EF4343` (Pathfinder); as text 5.55:1; fill with `#000000` text (A5) | `#B81E1E` (Pathfinder); as text 6.20:1; fill with white text 6.48:1 |
<!-- generated:status-colours:end -->

### 4.4 Create Cycle phase colours

From `PF-cycle` (SVG fills; high). The same four colours appear on `FT-create` (Lament, Discern, Build, Steward cards).

| Phase | Arc | Icon tile | Phase line (verbatim, `PF-cycle` / `FT-create`) | Lucide-style icon in the diagram |
| --- | --- | --- | --- | --- |
| 01 Lament | `#F9ED24` | `#FED900` | "We patiently refuse to rush past pain." | broken heart |
| 02 Discern | `#F05323` | `#FCB415` | "We seek God's wisdom before choosing a response." | compass |
| 03 Build | `#2BA649` | `#BAD983` | "We faithfully build in dependence on the Spirit." | code `</>` |
| 04 Steward | `#0D8FBB` | `#8ED8F8` | "We take responsibility for what we release." | hand holding a seedling |

<!-- generated:phase-contrast:start (tools/build_tokens.py; do not edit by hand) -->
Use these **only to mark the phases** (step indicators, tags, small fills with black text). Never use them as text on light backgrounds: **all four arc colours fail 4.5:1** on `#FAFAFA` (Lament 1.17:1, Discern 3.37:1, Build 3.02:1, Steward 3.55:1). On black they read better, but use them as marks there too, not as body text. Black text on any arc or tile colour passes: 5.7:1 to 17.2:1.
<!-- generated:phase-contrast:end -->

### 4.5 From `tokens.json` to CSS variables (for E03.S2)

E03.S2's rule is that the Tailwind theme and CSS variables come **only** from `tokens.json`. `tools/build_tokens.py` therefore generates [`tokens.css`](./tokens.css) from the same data, and `--check` fails if it is stale. E03.S2 copies or imports this file; it does not retype values.

**Mapping rule.** For every token `color.<theme>.<name>` in `tokens.json`:

1. Resolve references (`{source.pathfinder.dark.accent}` → `#FFD900`).
2. Emit `--<name>: H S% L%;` (one decimal, trailing `.0` dropped), the shadcn/ui triplet format. If the colour has alpha (`#RRGGBBAA`), emit `H S% L% / A` with A to two decimals (e.g. `--border: 0 0% 100% / 0.15;`). The script checks that every triplet paints the token's hex within 1/255 per channel.
3. Put the dark values in `:root, .dark` and the light values in `.light`.

Plus `--radius` (from `radius.base`) and `--font-display`, `--font-body`, `--font-mono` (from `typography.fontFamily`). The display stack starts with Noi Grotesk, but no Noi Grotesk file ships until FaithTech confirms the licence (T2); without it the browser uses Plus Jakarta Sans.

**Theme convention: dark is the default.** Pathfinder renders dark unless the user picks light, so:

| Where | Setting |
| --- | --- |
| CSS | `:root, .dark { …dark… }` and `.light { …light… }`. With no class (before JS runs, or JS off) the page is dark. |
| Tailwind | `darkMode: ["class"]`. The `dark:` variant only matches when `<html class="dark">`; prefer the variables over `dark:` overrides. |
| next-themes | `attribute="class"`, `defaultTheme="dark"`, `themes={["dark","light"]}`, `enableSystem={false}`, `storageKey="pathcreators-theme"` (Pathfinder uses `faithtech-pathfinder-theme`). |
| Tailwind colours | `<name>: "hsl(var(--<name>))"` for every token, e.g. `accent: { DEFAULT: "hsl(var(--accent))", foreground: "hsl(var(--accent-foreground))" }`, `link: "hsl(var(--link))"`, `sidebar: { DEFAULT: "hsl(var(--sidebar-background))", … }`, `chart: { 1: "hsl(var(--chart-1))", … }`. With Tailwind v4 the same goes in `@theme inline { --color-accent: hsl(var(--accent)); … }`. |
| Opacity modifiers | `bg-accent/90` etc. work on opaque tokens. **Never** put a modifier on a token that already has alpha (`border`, `sidebar-border`, `grid-dot`): `hsl(0 0% 100% / 0.15 / 0.5)` is invalid CSS. |

**Tokens beyond stock shadcn/ui:** `link` (text links and eyebrows, A1), `success`/`warning`/`info` with `-foreground` (§4.3), `chart-1…5`, `grid-dot`, and the X-10 foundation roles (§4.6): `surface`, `surface-raised`, `hover`, `subtle`, `border-strong`, `scrim`, `shadow-color`, and `<status>-subtle`, `<status>-subtle-foreground`, `<status>-border`. The sidebar set is `sidebar-background`, `sidebar-foreground`, `sidebar-primary`, `sidebar-primary-foreground`, `sidebar-accent`, `sidebar-accent-foreground`, `sidebar-border`, `sidebar-ring` (shadcn's Tailwind-v3 names; v4 calls the first one `--sidebar`).

**Chart colours** (proposed, low): dark uses FaithTech yellow, blue-100, green-200, orange-200 and a neutral grey; light uses darkened versions (`#8A6100`, `#16708F`, `#1F7A1F`, `#C75000`, `#575757`). All are at least 3:1 on background and card. Always label series or add patterns; never rely on colour alone.

### 4.6 Foundation roles (X-10 UI/UX modernisation)

PathCreators adds neutral roles so quiet controls never borrow the brand colour, and a subtle
variant of each status colour for tinted alerts and badges. Rules:

- **Yellow (`accent`) is the one colour moment**: the primary call to action, plus the dark focus
  ring and dark highlights (`primary`, `link`). No hover turns yellow: ghost, outline and secondary
  buttons, menu items and table rows hover to the neutral `hover` fill.
- **Light theme parity:** Pathfinder's light orange (`#EB6600`) and our earlier brown link
  (`#A84300`) are gone. Light `primary` and `link` are ink (`#141414`); links are underlined. The
  light focus ring stays `#C75000`, because a yellow ring fails 3:1 on light (A10).
- **Elevation** is a surface plus a border, and a shadow only from e1 up (§7).
- **Status:** `<status>` + `<status>-foreground` is the solid fill (badges that must shout); the
  default for alerts and status pills is `<status>-subtle` with `<status>-subtle-foreground` text
  and icon and a `<status>-border`. Status names: `success`, `warning`, `info`, `destructive`
  (components also accept `danger`).

<!-- generated:foundation-roles:start (tools/build_tokens.py; do not edit by hand) -->
| Role | Dark | Light | Use |
| --- | --- | --- | --- |
| `surface` | `#0A0A0A`; foreground 19.80:1, muted 7.85:1 | `#FFFFFF`; foreground 18.42:1, muted 7.23:1 | e0 panel one step above the canvas (tables, page sections). |
| `surface-raised` | `#171717`; foreground 17.93:1, muted 7.11:1 | `#FFFFFF`; foreground 18.42:1, muted 7.23:1 | e1-e3 surfaces: menus, popovers, toasts, dialogs, sheets. |
| `hover` | `#FFFFFF14`; foreground 18.42:1, muted 7.30:1 | `#0000000D`; foreground 15.74:1, muted 6.17:1 | Neutral hover/pressed fill for quiet controls (ghost, outline, secondary, menu items, table rows). Never yellow. |
| `subtle` | `#FFFFFF0A`; foreground 19.80:1, muted 7.85:1 | `#00000008`; foreground 16.46:1, muted 6.45:1 | Quiet neutral fill: table header, code block, segmented track. |
| `border-strong` | `#FFFFFF2E` | `#00000029` | Border of raised surfaces (e1-e3) and outline buttons. Decorative; form fields use `input`. |
| `scrim` | `#000000B8` | `#00000073` | Modal backdrop behind dialogs and sheets: dark in BOTH themes. |
| `shadow-color` | `#000000A3` | `#0000001F` | Colour of the e1-e3 elevation shadows. |
| `success-subtle` | bg `#32A43224` · text `#5FCB5F` 8.98:1 · border `#32A43266` | bg `#1F7A1F14` · text `#1A661A` 6.12:1 · border `#1F7A1F4D` | Tinted alert, subtle badge, status dot. |
| `warning-subtle` | bg `#FFB30021` · text `#FFC54D` 11.24:1 · border `#FFB30061` | bg `#FFB30026` · text `#7A4A00` 6.56:1 · border `#D18F0080` | Tinted alert, subtle badge, status dot. |
| `info-subtle` | bg `#8ADFFF1F` · text `#8ADFFF` 11.73:1 · border `#8ADFFF59` | bg `#16708F14` · text `#125C75` 6.42:1 · border `#16708F4D` | Tinted alert, subtle badge, status dot. |
| `destructive-subtle` | bg `#EF434324` · text `#FF8080` 7.79:1 · border `#EF434366` | bg `#B81E1E12` · text `#9E1A1A` 6.82:1 · border `#B81E1E4D` | Tinted alert, subtle badge, status dot. |
<!-- generated:foundation-roles:end -->

---

## 5. Typography

| Finding | Source · confidence |
| --- | --- |
| **Display face: Noi Grotesk, weight 500 only.** Applied to `h1…h6` and `.font-display`, always at weight 500 (Pathfinder's base rule forces 500, so `font-semibold`/`font-bold` on headings computes to 500). Letter-spacing 0. | `PF-CSS`; computed h1/h2/h3 = 500 · high |
| Pathfinder **self-hosts** `NoiGrotesk-Medium-Kj6PV_UU.woff2` and injects the `@font-face` from JS. faithtech.com loads Noi Grotesk Regular 400, Medium 500 and Semibold 600 as TTF from the Webflow CDN. | `PF-JS`; `FT-CSS` · high |
| **Noi Grotesk is a commercial typeface.** Whether PathCreators may use it is **unconfirmed** (T2). Fallback stack in Pathfinder: `Plus Jakarta Sans Variable` (OFL, bundled via @fontsource, weights 200–800), then `Plus Jakarta Sans`, then `sans-serif`. | `PF-CSS` · high (licence status: low) |
| **Body face: Inter Variable** (OFL), weights 100–900, self-hosted via @fontsource (latin, latin-ext, cyrillic, greek, vietnamese subsets). faithtech.com also uses Inter (300/400/500/700). | `PF-CSS`; `document.fonts` · high |
| **Accent face (faithtech.com only): Avril** (400/600). Used for single swapped glyphs inside headlines, such as the stylised letters in "community", "Jesus" and "FaithTech". Not used in Pathfinder. | `FT-CSS`; `faithtech-home-desktop.jpg` · medium |
| **Mono:** Tailwind's default `ui-monospace, SFMono-Regular, Menlo, …` stack. No brand mono. | `PF-CSS` · high |
| The stacked logo's "FAITHTECH" wordmark is a wide monospaced or techno face, part of the logo artwork. Don't typeset it yourself. | `assets/pathfinder__faithtech-logo-CumjOuzn.png` · medium |

**PathCreators type scale** (X-10; `typography.scale` in `tokens.json`). Use `type-<role>`
(family, size, leading, tracking, weight) or `text-<role>` (all but the family). `PageHeader` owns
the h1. Headings use the display face except h3/h4, which are Inter semibold so card titles read
as UI, not as headlines.

<!-- generated:type-scale:start (tools/build_tokens.py; do not edit by hand) -->
| Role | Size / line height | Tracking | Face, weight | Utility |
| --- | --- | --- | --- | --- |
| display | 40/44 | -0.02em | display 500 | `type-display` |
| h1 | 30/36 | -0.015em | display 500 | `type-h1` |
| h1-compact | 24/30 | -0.01em | display 500 | (`type-h1` below `sm`) |
| h2 | 20/28 | 0em | display 500 | `type-h2` |
| h3 | 16/24 | 0em | body 600 | `type-h3` |
| h4 | 14/20 | 0em | body 600 | `type-h4` |
| body | 15/24 | 0em | body 400 | `type-body` |
| small | 14/20 | 0em | body 400 | `type-small` |
| label | 14/20 | 0em | body 500 | `type-label` |
| caption | 12/16 | 0em | body 500 | `type-caption` |
| mono | 13/20 | 0em | mono 400 | `type-mono` |
<!-- generated:type-scale:end -->

**Spacing roles** (`space` in `tokens.json`, Tailwind `gap-field`, `p-card`, `space-y-section`):
inline 8 · stack 12 · field 16 · card-dense 20 · card 24 (also PageHeader to content) · section 40.
Containers: `max-w-narrow` (36rem, focused task flows), `max-w-content` (64rem, forms and
settings), `max-w-page` (1400px, tables and dashboards).

**Type scale used by Pathfinder** (Tailwind defaults; `PF-CSS` high; measured sizes `PF-auth` medium):

| Role | Classes | Size / line-height | Weight | Example (verbatim) |
| --- | --- | --- | --- | --- |
| Hero title | `font-display text-4xl sm:text-5xl lg:text-6xl leading-[0.98] capitalize` | 36 → 48 → 60px / 0.98 | 500 | "Create **Pathfinder**" (second word in `text-primary` in Pathfinder; use `text-link` in PathCreators) |
| Panel title | `font-display text-4xl capitalize` | 36/40 | 500 | "FaithTech Create Pathfinder" |
| Section title | `font-display text-2xl` | 24/32 | 500 | "Welcome back", "Reset password" |
| Subsection | `font-display text-lg` | 18/28 | 500 | "What is Create?" |
| Card title (shadcn) | `text-2xl font-semibold leading-none tracking-tight` | 24/24, −0.025em | 600 → 500 on `font-display` | "Program Progress" |
| Eyebrow | `text-xs font-bold capitalize text-link` (Pathfinder: `text-primary`, which fails AA in light, A2) | 12/16 | 700 | "Your Create dashboard" |
| Body | `text-base` | 16/24 | 400 | |
| Lead | `text-lg` | 18/28 | 400 | the sign-in tagline |
| Label / button | `text-sm font-medium` | 14/20 | 500 | "Email", "Sign In" |
| Small / helper | `text-xs` / `text-sm text-muted-foreground` | 12/16, 14/20 | 400–500 | "Forgot password?" |
| Stat number | `font-display text-3xl` | 30/36 | 500 | "34%" |

Note on case: Pathfinder writes **titles in sentence case or title case and applies `capitalize`** to eyebrows and titles. We saw **no ALL-CAPS labels** on the screens and recipes we captured. faithtech.com does use uppercase labels (`LABEL 14`, 600, +0.06em, Noi Grotesk) for eyebrows such as "OUR PURPOSE" and "CREATE" (`FT-styles`; high).

faithtech.com's own scale is larger and tighter: h1 80px/1.0 at −0.03em; display 120px (the "FaithTech Create" hero); h2 56/48px; body 16/24 at −0.03em (`FT-CSS`, computed; high). Use it only for marketing pages, if ever.

---

## 6. Spacing and layout

| Finding | Source · confidence |
| --- | --- |
| Tailwind **4px spacing scale**. Common values in Pathfinder markup: `p-6` (cards), `p-7 sm:p-10 lg:p-12` (hero), `space-y-4` (form fields), `space-y-12` (dashboard sections), `gap-2` (button icon gap), `mt-6` (form top). | `PF-JS`, `PF-CSS` · high |
| Container: `max-width: 1400px`, `padding-inline: 2rem` (shadcn default). | `PF-CSS` · high |
| Breakpoints: `sm` 640, `md` 768, `lg` 1024, `2xl` 1400. No `xl` rules are emitted. | `PF-CSS` · high |
| Sign-in layout: a **50/50 split** at desktop (photo with a yellow panel on the left, form column ≈384px wide centred on the right). The phone layout is one column, with the photo panel removed. | `pathfinder-signin-dark-desktop.jpg`, `…-phone.jpg` · medium |
| Dashboard hero: two-column grid `lg:grid-cols-[40%_1fr]`, `lg:min-h-[460px]`, `border border-foreground/30`, `rounded-lg`. | `PF-JS` · high |
| Controls: inputs and buttons are `h-10` (40px) by default; the auth screen enlarges them to `h-11` (44px), which meets the 44px touch-target guideline. | `PF-JS`; computed 44px · high |
| faithtech.com: 90rem site width, 1rem gutter, section spacing 4/6/10rem. | `FT-CSS` · high |

---

## 7. Shape, borders, elevation

| Finding | Source · confidence |
| --- | --- |
| `--radius: 8px`. Buttons, cards, selects and the hero all use `rounded-lg` (8px). Inputs and sm/lg buttons use `rounded-md` (6px). Badges are `rounded-full`. | `PF-CSS`; computed radii 8px/6px · high |
| **Square accents:** the progress bar and the stat grid are `rounded-none`, a deliberate "technical" note against the 8px cards. | `PF-JS` · high |
| **Flat, not floaty.** Feature cards are `shadow-none`. Separation comes from 1px borders (`border-foreground/30` on the hero, `--border` elsewhere) and from solid colour blocks. Only shadcn defaults (`shadow-sm` on cards, `shadow-md`/`shadow-lg` on menus, dialogs and toasts) add elevation. | `PF-JS`, `PF-CSS` · high |
| **Technical grid backdrop:** `.technical-grid::before`, a fixed full-page layer with 2px `--grid-dot` dots every 48px. faithtech.com uses a similar dotted grid on its dark Create section. | `PF-CSS`; `faithtech-home-desktop.jpg` · high / medium |
| **PathCreators elevation (X-10):** e0 = `bg-card` or `bg-surface` + 1px `border`, no shadow (cards, tables); e1 = `bg-surface-raised` + `border-strong` + `shadow-e1` (menus, popovers, toasts); e2 = the same with `shadow-e2` over the `scrim` (dialogs, sheets); e3 = `shadow-e3` (anything above a dialog). Cards dropped `shadow-sm`. Radii: 6px inputs, 8px buttons, cards, dialogs and menus; badges `rounded-full`; progress stays square. | X-10 · low |
| faithtech.com radii: 0.1875 / 0.25 / 0.375 / 0.5rem and fully round. Border width 0.094rem (1.5px). | `FT-CSS` · high |

<!-- generated:elevation:start (tools/build_tokens.py; do not edit by hand) -->
| Level | Shadow | Use |
| --- | --- | --- |
| `shadow-e0` | none | Flat: a 1px `border` on `card`/`surface`, no shadow (cards, tables). |
| `shadow-e1` | 0px 1px 2px 0px, 0px 4px 12px -2px | Menus, popovers, toasts: `surface-raised` + `border-strong` + this shadow. The colour is the theme's `shadow-color`. |
| `shadow-e2` | 0px 2px 4px 0px, 0px 12px 32px -8px | Dialogs and sheets, over the `scrim`. |
| `shadow-e3` | 0px 4px 8px 0px, 0px 24px 56px -12px | Command palette and anything above a dialog. |
<!-- generated:elevation:end -->

---

## 8. Iconography

| Finding | Source · confidence |
| --- | --- |
| **Lucide** (`lucide-react` v0.462.0, ISC licence): outline icons, 24px grid, 2px stroke. In buttons they render at `size-4` (16px) with `gap-2`. Icons seen on public screens: `globe`, `chevron-down`, `external-link`, plus `check` in the select. | `PF-JS` licence header; DOM `svg.lucide-*` · high |
| The Create Cycle diagram uses **line icons in coloured square tiles** (broken heart, compass, code brackets, hand with seedling) with black strokes, Lucide-like. | `PF-cycle` · medium |
| faithtech.com uses the same tile idea (an icon in a light-blue rounded square on `/create`) and the **arrow tile** (↗/↘) as a recurring "go" motif. | `FT-create`, `FT-home` · medium |
| **Rule for PathCreators:** use Lucide, outline style, 16px in controls and 20–24px standalone, coloured with the current text colour. Use coloured tiles only for phase or category markers. | derived · low |

---

## 9. Imagery and illustration

| Finding | Source · confidence |
| --- | --- |
| **Real community photography:** people building together at FaithTech events, candid, warm and slightly washed out (`community-hack-nyc-hero.webp` behind a 40% white veil on sign-in). Alt text: "FaithTech community gathering". | `PF-auth`; `PF-JS` `backdropAlt` · high |
| faithtech.com: full-bleed candid event photos (often with a dark overlay and white headline), video thumbnails with a centred play button, and some stylised editorial illustrations on resource cards. | `FT-home`, `FT-create` · medium |
| **Diagram style:** flat, thick strokes, saturated brand colours on black (or white in the light variant), numbered square badges ("01"–"04"). | `PF-cycle` · high |
| Explainer video: "What is Create?" is a Google Drive video embed with an "Open in new tab" button. | `PF-auth` · high |
| **Rule for PathCreators:** prefer real FaithTech community photos (supplied by FaithTech with rights) over stock. Don't use AI-generated people. Diagrams follow the Create Cycle style. | derived · low |

---

## 10. Components (recipes from Pathfinder's bundle)

These recipes start from Pathfinder's class strings in `PF-JS` (high) and apply PathCreators' accessibility fixes, so **E03.S2 should use these, not Pathfinder's originals**. Every recipe passes AA in both themes with `tokens.css`; the pairs are in `build_tokens.py --check`. Changes from Pathfinder are marked **Δ**.

| Component | Recipe | Notes |
| --- | --- | --- |
| **Button** (base) | `inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-lg text-sm font-medium ring-offset-background transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4` | |
| Button variants | `default: bg-accent text-accent-foreground hover:bg-accent/90` · `destructive: bg-destructive text-destructive-foreground hover:bg-destructive/90` · `outline: border border-border-strong bg-transparent hover:bg-hover` **Δ** · `secondary: bg-secondary text-secondary-foreground hover:bg-hover` **Δ** · `ghost: hover:bg-hover` **Δ** · `link: text-link underline underline-offset-4` **Δ** | Default = **accent** (see §4.1). **Δ (X-10)** quiet buttons hover to the neutral `hover` fill, never yellow. **Δ** disabled = `bg-muted text-muted-foreground`, no 50% opacity on yellow. **Δ** link: `text-link`, not `text-primary` (A2), always underlined. |
| Button sizes | `default: h-10 px-4 py-2` · `sm: h-9 rounded-md px-3` · `lg: h-11 rounded-md px-8` · `icon: h-10 w-10` | Auth uses `h-11` |
| **Input** | `flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-base md:text-sm placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2` | 16px text on mobile avoids iOS zoom |
| **Card** | `rounded-lg border bg-card text-card-foreground` (e0, **Δ** no shadow); header `p-6 space-y-1.5`; content `p-6 pt-0` | `elevation="raised"` = e1 |
| **Alert** **Δ** | `rounded-lg border px-4 py-3`; status variants `border-<status>-border bg-<status>-subtle`, icon in `text-<status>-subtle-foreground`, title in `foreground` | Tinted, not solid slabs (X-10) |
| Feature card | `bg-accent text-accent-foreground shadow-none` with a `border-accent-foreground/20` divider | "Program Progress" card |
| **Badge** | `inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold`; default `border-transparent bg-primary text-primary-foreground hover:bg-primary/80`; status badges `bg-success text-success-foreground`, `bg-warning text-warning-foreground`, `bg-info text-info-foreground` | Never `text-warning` (A11) |
| **Select trigger** | `h-9 rounded-lg border bg-background px-3 gap-1.5` + Lucide `globe` and `chevron-down` | Language picker |
| **Progress** | `h-4 rounded-none bg-secondary [&>div]:rounded-none` | Square bar |
| **Stat grid** | `grid grid-cols-3 divide-x border`, number in `font-display text-3xl`; the "current" cell is `bg-primary text-primary-foreground` | |
| **Eyebrow** | `text-xs font-bold capitalize text-link` **Δ** | Pathfinder: `text-primary` (A2) |
| **Text link** | `text-link underline-offset-4 hover:underline rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2` **Δ** | Pathfinder's "Forgot password?" has no focus ring (A7) |
| **Focus** | 2px ring in `--ring` with a 2px offset in `--background`. Measured in Pathfinder: `0 0 0 2px #000, 0 0 0 4px #FFF538` (dark); `0 0 0 2px #FAFAFA, 0 0 0 4px #EB6600` (light). **Δ** PathCreators light `ring` is `#C75000` so it also reaches 3:1 on muted and secondary surfaces (A10) | `component-focus-ring-*.png` (medium) |
| **Toasts** | Sonner, themed: `bg-surface-raised border-border-strong shadow-e1`, `aria-live="polite"` (`components/ui/toaster.tsx`) | |

**Motion:** Radix `animate-in`/`animate-out` at **150ms** (fade and zoom-95); a hover lift utility (`hover:-translate-y-1`) is present; `transition-colors` on buttons (`PF-CSS`; high). Calm, quick and functional. No decorative animation was seen.

---

## 11. Voice and tone (summary)

Full guide with do/don't pairs, error patterns and CLI examples: [`voice-and-copy.md`](./voice-and-copy.md).

| Trait | Verbatim evidence | Source · confidence |
| --- | --- | --- |
| **Purpose first, faith explicit.** It names *why* before *what*. | "Building technology redemptively in the Way of Jesus. Follow this program with your team to build transformative technology while being transformed as builders together." | `PF-auth` · high |
| | "Build technology in the way of Jesus." | `FT-create` · high |
| **Communal: "we", "your team", "together".** | "Create an account to join your team" · "Track your team's progress through the Create program." | `PF-JS` · high |
| **Plain, short UI strings** in sentence case, with labels that are verbs. | "Sign in to continue your program" · "Send reset link" · "Continue Module {{n}}" · "Back to dashboard" | `PF-JS` · high |
| **Gentle and reassuring when things go wrong.** It names the problem and offers the next step. | "This reset link has expired or was already used. Request a new one." · "No problem — you can add your team and challenge from the dashboard as soon as it's formed." · "Not quite ready" / "{{count}} answer still needs attention before you can submit." | `PF-JS` · high |
| **Reflective, scripture-shaped vocabulary** for the method, kept out of the mechanics. | "We patiently refuse to rush past pain." · "Timelines matter … but they should remain flexible enough to accommodate the leading of the Holy Spirit." | `PF-cycle`, `PF-JS` · high |
| **Humble, not hype.** FaithTech pillars include "Don't take ourselves too seriously." | "FaithTech pillars: It all points back to Jesus · Led by the Spirit · Take a sacrificial posture · People over products · Don't take ourselves too seriously." | `PF-JS` (leader guide) · high |
| Spelling is mostly US ("program") with some UK forms ("honours", "programme", "Analysing"). | | `PF-JS` · high |

---

## 12. Accessibility findings and adjustments

NFR-10 requires WCAG 2.1 AA for PathCreators. Most of Pathfinder's palette passes easily: the dark theme is high contrast. We found these gaps in the source, and [`tokens.json`](./tokens.json) adjusts them (each adjusted token carries `"adjusted": true` and the original value). Every ratio in the table below is computed by `tools/build_tokens.py` and written into this file by it (high). Colours with alpha are composited over their real background first, so a translucent border is measured as the colour the browser paints.

<a id="accessibility-adjustments"></a>

<!-- generated:accessibility-table:start (tools/build_tokens.py; do not edit by hand) -->
| # | Finding in Pathfinder (or in our proposal) | Ratio | WCAG | PathCreators token |
| --- | --- | --- | --- | --- |
| A1 | Light theme link text `#C75000` at 12–14px on `#FAFAFA` | 4.40:1 | 1.4.3 needs 4.5:1 | `color.light.link` = **`#141414`**, ink with an underline (17.65:1; 15.74:1 on muted; 15.04:1 on secondary). First adjusted to `#A84300`; X-10 replaced the brown with ink for brand parity. Links, the `link` button variant and eyebrows use `text-link`. |
| A2 | Light `--primary` `#EB6600` used as text (Pathfinder's link button, eyebrows) | 3.13:1 | 1.4.3 | Light `primary` is now ink **`#141414`** (X-10 brand parity), with white text 18.42:1; orange is no longer used. Text uses `link` (A1); the ring uses `ring` (A10). |
| A3 | Dark form-field border, white @ 15% on black | 1.39:1 | 1.4.11 needs 3:1 | `color.dark.input` = **`#7A7A7A`** (4.89:1; 4.29:1 on card; 3.62:1 on muted). Decorative `border` unchanged. |
| A4 | Light form-field border, black @ 28% on `#FAFAFA` | 1.99:1 | 1.4.11 | `color.light.input` = **`#808080`** (3.78:1; 3.37:1 on muted; 3.22:1 on secondary) |
| A5 | Dark destructive button: white on `#EF4343` | 3.78:1 | 1.4.3 | `color.dark.destructive-foreground` = **`#000000`** (5.55:1; 4.63:1 on hover `destructive/90`) |
| A6 | Black logo (ink `#16160C`) on black background (phone sign-in) | 1.15:1 | 1.1.1 / 1.4.11 | Use a white or knockout logo on dark (lockup sketches render in `currentColor`) |
| A7 | "Forgot password?" text button shows **no focus indicator** when tabbed to (box-shadow none) | n/a | 2.4.7 | Every interactive element gets the 2px ring, including text links |
| A8 | Yellow `#FFD900` button on light `#FAFAFA` has a weak edge. The label carries meaning, so this passes, but don't rely on yellow alone to show that something is a button. | 1.33:1 | n/a | Keep a text label on every button |
| A9 | We could not check whether the "What is Create?" Google Drive embed has captions | n/a | 1.2.2 | PathCreators videos ship with captions. Pathfinder's own walkthrough videos already have `.vtt` files (`PF-JS`). |
| A10 | Light focus ring `#EB6600` on muted / secondary surfaces | 2.79:1 / 2.66:1 | 1.4.11 | `color.light.ring` = **`#C75000`** (Pathfinder's own `--primary-text`): 4.40:1 / 3.92:1 / 3.75:1 on background / muted / secondary |
| A11 | Proposed light `warning` `#FFB300` used as text or as a bare icon | 1.72:1 | 1.4.3 / 1.4.11 | **Forbidden as text in both themes** (and as a bare icon on light). Warnings use a `bg-warning text-warning-foreground` fill (10.83:1 light, 11.70:1 dark), or an icon next to `foreground` text. |

`python3 docs/brand/tools/build_tokens.py --check` runs all 232 theme contrast pairs (116 per theme: text 4.5:1, UI 3:1, hover states with their opacity modifier). They all pass with the adjusted tokens. It also lists the forbidden uses above with their (failing) ratios, and fails if `tokens.json`, `tokens.css` or this table are out of date.
<!-- generated:accessibility-table:end -->

---

## 13. What we could not capture

- **Screens behind sign-in** (dashboard, modules, team, facilitator, admin). We did not sign in, by rule. Their **markup, classes and English copy** are in the public JS bundle (`PF-JS`), and we used those with confidence high. We have **no screenshots** of them. The dashboard description in §6 and §10 comes from the bundle, not from pixels.
- **Sanity CMS content** (module titles, `tileColor` per module, teaching text): loaded after sign-in.
- **The FaithTech Playbook 2.0** (linked from `FT-create`): not downloaded. It probably holds the canonical Create Cycle language.
- **Official logo vectors, clear-space rules, font licences, the status of the lime `#C6FB50` swatch.** These are questions for T2.

---

## 14. Screenshot index (`screenshots/`)

All JPEG/PNG files are under 500 KB. Long faithtech.com pages are clipped.

**People are not identifiable.** The sign-in and sign-up screenshots, the sign-in card crop and the social preview show a real event photo (attendees and a presenter) and the presenter of the "What is Create?" video. Those areas are pixelated and blurred; the yellow text panel and the form stay sharp, because layout and colour are all we need. `faithtech-about-desktop.jpg` is cropped above the staff grid. After any re-capture, run `tools/redact_people.py` before committing.

| File | What | Width |
| --- | --- | --- |
| `pathfinder-signin-dark-desktop.jpg` / `-phone.jpg` | Sign-in, default dark theme (photo and video faces blurred) | 1440 / 390 |
| `pathfinder-signin-light-desktop.jpg` / `-phone.jpg` | Sign-in, light theme | 1440 / 390 |
| `pathfinder-signup-dark-desktop.jpg` / `-light-…` | Sign-up view (toggle only) | 1440 |
| `pathfinder-forgot-password-dark-desktop.jpg` / `-phone.jpg` | Reset password: full-height yellow panel | 1440 / 390 |
| `pathfinder-404-dark-desktop.jpg` | Not-found page | 1440 |
| `component-signin-card-dark.png` / `-light.png` | Form column: inputs, button, link, video card | crop |
| `component-language-menu-dark.png` / `-light.png` | Select / dropdown with check icon | crop |
| `component-focus-ring-dark.png` / `-light.png` | Keyboard focus ring on an input | crop |
| `faithtech-home-desktop.jpg` / `-phone.jpg` | faithtech.com home | 1440 / 390 |
| `faithtech-create-desktop.jpg` / `-phone.jpg` | faithtech.com/create, with the 4 Create Cycle cards | 1440 / 390 |
| `faithtech-about-desktop.jpg` | faithtech.com/about, cropped above the staff grid | 1440 |
| `faithtech-styles-desktop.jpg` | faithtech.com Webflow style guide (typography, clipped) | 1440 |
| `lockup-proposals-preview.png` | PathCreators lockup sketches A/B/C on dark and light | 1180 |

---

## 15. Demo: walk through this guide next to the live site

1. Open https://pathfinder.faithtech.com/auth next to `screenshots/pathfinder-signin-dark-desktop.jpg`. Point out the black canvas, the yellow `#FFD900` panel and button, the `#FFF538` links, Noi Grotesk headings and Inter body (§1, §4.1, §5).
2. Open DevTools → Elements → `<html>`. Show the `:root` variables (`--accent: 51 100% 50%`, `--primary: 57 100% 61%`, `--radius: 8px`) and compare them with `tokens.json` → `source.pathfinder.dark` (§4.1).
3. In the console run `localStorage.setItem('faithtech-pathfinder-theme','light'); location.reload()` to show the light theme, the orange links and the A1 contrast gap (§4.1, §12). Set it back to `'dark'`.
4. Press Tab through the form. Show the yellow focus ring, and that "Forgot password?" has none (A7).
5. Resize to 390px wide. The yellow panel disappears and the black logo vanishes on black (A6).
6. Open https://www.faithtech.com/create. Show the four Create Cycle cards and the shared yellow, blue and orange palette (§4.2, §4.4).
7. Finish on `screenshots/lockup-proposals-preview.png` and [`review-request.md`](./review-request.md), the questions FaithTech needs to answer.
