# Brand assets (reference copies)

> **Usage rights: UNCONFIRMED.** Every file in this folder was downloaded from a public FaithTech or Pathfinder URL on 2026-11-28 so the team can see what the ecosystem uses. These files are **for reference only**. Do not ship them in the product until FaithTech supplies official files and confirms PathCreators may use them (E03.S1.T2, [`../review-request.md`](../review-request.md)).

Files are named `<site>__<original file name>`, keeping the original names so each one can be traced back to its source.

| File | Source URL | What it is |
| --- | --- | --- |
| `pathfinder__faithtech-logo-CumjOuzn.png` | https://pathfinder.faithtech.com/assets/faithtech-logo-CumjOuzn.png | FaithTech stacked logo (mark + "FAITHTECH" wordmark), 568×672, ink `#16160C`, transparent background. Pathfinder renders it black (`brightness-0`). |
| `faithtech__mark-inline.svg` | Inline `<svg>` in the header home link of https://www.faithtech.com/ | FaithTech mark only (vector, `currentColor`). Extracted from the DOM; a dangling `clip-path` reference was removed. |
| `faithtech__Frame-106.png` | https://cdn.prod.website-files.com/68cae626f11482f01718b55c/68cae626f11482f01718b5cd_Frame%20106.png | faithtech.com apple-touch-icon, 256²: black mark on an orange `#FFB300` tile. |
| `faithtech__Frame-106-1.png` | https://cdn.prod.website-files.com/68cae626f11482f01718b55c/68cae626f11482f01718b601_Frame%20106-1.png | faithtech.com favicon, 32². |
| `pathfinder__favicon.ico` | https://pathfinder.faithtech.com/favicon.ico | Pathfinder favicon, 256². The stacked logo is cropped, so the wordmark is cut off. Shown as a "don't". |
| `pathfinder__faithtech-tile-arrow-DTe2o7nj.png` | https://pathfinder.faithtech.com/assets/faithtech-tile-arrow-DTe2o7nj.png | Arrow-tile motif (↗ on yellow `#FFF737`), 233². |
| `pathfinder__Create_Cycle-BXjWdjWQ.svg` | https://pathfinder.faithtech.com/assets/Create_Cycle-BXjWdjWQ.svg | Create Cycle (4D) diagram, dark variant. |
| `pathfinder__Create_Cycle_light-BRj99zuB.svg` | https://pathfinder.faithtech.com/assets/Create_Cycle_light-BRj99zuB.svg | Create Cycle diagram, light variant. |
| `pathfinder__pathfinder-social-preview.jpg` | https://faithtech-pathfinder.lovable.app/__l5e/assets-v1/a426fb53-07df-4c51-939d-2fa5dd9bb334/pathfinder-social-preview.jpg | Pathfinder `og:image` (1200×630). The event photo is blurred in our copy so attendees cannot be identified (`../tools/redact_people.py`). |
| `lockup-proposals/DRAFT-*.svg` | Made by us ([`../tools/render_lockups.py`](../tools/render_lockups.py)) | **Unapproved draft sketches** of PathCreators lockup options A/B/C for FaithTech to choose from. They reuse the FaithTech mark above and carry a visible DRAFT label. Not artwork; do not ship. See [`lockup-proposals/README.md`](./lockup-proposals/README.md). |

## Fonts: references only, no files

Font files are licensed, so we record where they load from and **do not store them here**.

| Family | Loaded from | Licence |
| --- | --- | --- |
| Noi Grotesk Medium 500 (Pathfinder headings) | https://pathfinder.faithtech.com/assets/NoiGrotesk-Medium-Kj6PV_UU.woff2 | Commercial. Whether PathCreators may use it is **unconfirmed** (T2). |
| Noi Grotesk Regular / Medium / Semibold (faithtech.com) | `https://cdn.prod.website-files.com/68cae626f11482f01718b55c/…_NoiGrotesk-{Regular,Medium,Semibold}.ttf` | Commercial. Unconfirmed. |
| Avril Regular / SemiBold (faithtech.com accent only) | `https://cdn.prod.website-files.com/68cae626f11482f01718b55c/…_Avril-{Regular,SemiBold}.otf` | Commercial (assumed). Unconfirmed. |
| Inter Variable | Pathfinder self-hosts it via @fontsource (`/assets/inter-*-wght-normal-*.woff2`) | SIL OFL 1.1. Free to use: install `@fontsource-variable/inter`. |
| Plus Jakarta Sans Variable (display fallback) | Pathfinder self-hosts it via @fontsource | SIL OFL 1.1. Free to use: install `@fontsource-variable/plus-jakarta-sans`. |
