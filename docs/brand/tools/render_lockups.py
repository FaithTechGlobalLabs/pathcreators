"""DRAFT PathCreators lockup options for the FaithTech review (E03.S1.T2).

Writes three SVG sketches to docs/brand/assets/lockup-proposals/DRAFT-*.svg and
renders a side-by-side preview (dark + light backgrounds) to
docs/brand/screenshots/lockup-proposals-preview.png.

These are UNAPPROVED DRAFTS for discussion, not artwork. FaithTech has not agreed
to any endorsement line or to the use of its mark; every SVG carries a visible
"DRAFT" label and must not ship. Until FaithTech approves a lockup (T2), the
product uses a neutral text wordmark "PathCreators" (see the brand guide, §3).

The sketches reuse the FaithTech mark as served on faithtech.com (usage rights
unconfirmed) and set "PathCreators" in Plus Jakarta Sans, the open (SIL OFL 1.1)
fallback in Pathfinder's display stack. The commercial Noi Grotesk is NOT used:
its licence for PathCreators is unconfirmed. The preview loads Plus Jakarta Sans
and Inter from the pinned @fontsource npm packages on jsDelivr at render time;
no font file is stored in this repo and no FaithTech/Pathfinder URL is fetched.

    uv run --with playwright==1.65.2 playwright install chromium   # once (Chromium rev 1255)
    uv run --with playwright==1.65.2 python docs/brand/tools/render_lockups.py
"""

from __future__ import annotations

import re
from pathlib import Path

from playwright.sync_api import sync_playwright

BRAND = Path(__file__).resolve().parent.parent
MARK_SVG = BRAND / "assets" / "faithtech__mark-inline.svg"
OUT = BRAND / "assets" / "lockup-proposals"
PREVIEW = BRAND / "screenshots" / "lockup-proposals-preview.png"

DISPLAY = "'Plus Jakarta Sans Variable', 'Plus Jakarta Sans', Inter, sans-serif"  # open fallback only
BODY = "'Inter Variable', Inter, system-ui, sans-serif"
HIGHLIGHT = "fill: var(--pc-highlight, #FFF538)"  # Pathfinder dark --primary; light theme overrides
TILE = "#FFF737"  # faithtech.com --brand--yellow-100 (tile-arrow tile)
INK = "#16160C"   # faithtech.com --swatch--dark


def mark_paths() -> str:
    svg = MARK_SVG.read_text()
    return "".join(re.findall(r"<path[^>]*></path>", svg))


def mark(x: float, y: float, height: float) -> str:
    s = height / 48
    return f'<g transform="translate({x} {y}) scale({s:.4f})" fill="currentColor">{mark_paths()}</g>'


def tile_arrow(x: float, y: float, size: float) -> str:
    """The yellow arrow tile motif (faithtech.com / Pathfinder dashboard)."""
    k = size / 233  # traced from faithtech-tile-arrow PNG (233px)
    return (f'<g transform="translate({x} {y}) scale({k:.4f})">'
            f'<rect width="233" height="233" rx="16" fill="{TILE}"/>'
            f'<path d="M80 58 H176 V154 M176 58 L54 180" fill="none" stroke="{INK}" stroke-width="16"/>'
            f'</g>')


DRAFT_NOTE = "DRAFT - not approved by FaithTech - do not ship"


def svg(w: int, h: int, body: str, title: str) -> str:
    """Wrap a sketch; adds a visible DRAFT label in an extra 18px strip at the bottom."""
    title = f"DRAFT (unapproved): {title}"
    label = (f'<text x="0" y="{h + 13}" font-family="{BODY}" font-weight="700" font-size="10" '
             f'letter-spacing="1" fill="#E5484D">{DRAFT_NOTE.upper()}</text>')
    return (f'<!-- {DRAFT_NOTE}. Sketch for E03.S1.T2 only; see README.md in this folder. -->\n'
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h + 18}" width="{w}" '
            f'height="{h + 18}" role="img" aria-label="{title}" color="#FFFFFF"><title>{title}</title>'
            f'<desc>{DRAFT_NOTE}.</desc>{body}{label}</svg>\n')


def option_a() -> str:
    """Endorsed: FaithTech mark | PathCreators, endorsement line under the name."""
    body = (mark(0, 14, 64)
            + '<rect x="62" y="14" width="2" height="64" fill="currentColor" opacity=".35"/>'
            + f'<text x="84" y="56" font-family="{DISPLAY}" font-weight="500" font-size="46" '
              f'fill="currentColor">PathCreators</text>'
            + f'<text x="86" y="80" font-family="{BODY}" font-weight="600" font-size="12" '
              f'letter-spacing="1.6" fill="currentColor" opacity=".72">A PATHFINDER SERVICE · FAITHTECH</text>')
    return svg(420, 92, body, "Option A: PathCreators, a Pathfinder service by FaithTech (endorsed lockup)")


def option_b() -> str:
    """Pathfinder family: mirrors the 'Create / Pathfinder' hero with the arrow tile."""
    body = (tile_arrow(0, 6, 80)
            + f'<text x="100" y="30" font-family="{BODY}" font-weight="700" font-size="13" '
              f'fill="currentColor" opacity=".72">FaithTech Create</text>'
            + f'<text x="98" y="78" font-family="{DISPLAY}" font-weight="500" font-size="46" '
              f'fill="currentColor">Path<tspan style="{HIGHLIGHT}">Creators</tspan></text>')
    return svg(420, 92, body, "Option B: FaithTech Create PathCreators with the arrow tile (Pathfinder family)")


def option_c() -> str:
    """Inline header lockup: 'PathCreators · FaithTech' (the plan's working lockup)."""
    body = (f'<text x="0" y="34" font-family="{DISPLAY}" font-weight="500" font-size="30" '
            f'fill="currentColor">PathCreators</text>'
            + '<circle cx="206" cy="24" r="3" fill="currentColor" opacity=".5"/>'
            + mark(222, 8, 32)
            + f'<text x="250" y="33" font-family="{BODY}" font-weight="600" font-size="18" '
              f'fill="currentColor">FaithTech</text>')
    return svg(350, 48, body, "Option C: PathCreators · FaithTech (inline header lockup)")


# Open fonts only (SIL OFL 1.1), from the pinned npm packages Pathfinder itself bundles.
FONTSOURCE = "https://cdn.jsdelivr.net/npm/@fontsource-variable"
FONT_CSS = f"""
@font-face {{ font-family: 'Plus Jakarta Sans Variable'; font-weight: 200 800;
  src: url('{FONTSOURCE}/plus-jakarta-sans@5.2.8/files/plus-jakarta-sans-latin-wght-normal.woff2') format('woff2'); }}
@font-face {{ font-family: 'Inter Variable'; font-weight: 100 900;
  src: url('{FONTSOURCE}/inter@5.2.8/files/inter-latin-wght-normal.woff2') format('woff2'); }}
"""


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    options = {"DRAFT-a-endorsed": option_a(), "DRAFT-b-pathfinder-family": option_b(),
               "DRAFT-c-inline-header": option_c()}
    for name, content in options.items():
        (OUT / f"{name}.svg").write_text(content)

    banner = (f'<div class="banner">{DRAFT_NOTE.upper()}. Sketches for discussion (E03.S1.T2). '
              'Until FaithTech approves, PathCreators ships a plain text wordmark.</div>')
    cells = banner + "".join(
        f'<div class="row"><div class="lbl">{n.upper()}</div>'
        f'<div class="dark">{s}</div><div class="light">{s}</div></div>' for n, s in options.items())
    html = f"""<!doctype html><html><head><meta charset="utf-8"><style>{FONT_CSS}
      body {{ margin:0; font-family: Inter, sans-serif; background:#fff; }}
      .row {{ display:grid; grid-template-columns: 170px 1fr 1fr; align-items:stretch; }}
      .banner {{ padding:12px 24px; background:#E5484D; color:#fff; font: 700 14px/1.4 'Inter Variable', sans-serif; }}
      .lbl {{ padding:24px; font: 600 13px/1.4 'Inter Variable', sans-serif; letter-spacing:.08em; }}
      .dark, .light {{ padding:28px 32px; display:flex; align-items:center; }}
      .dark {{ background:#000; }}
      .light {{ background:#FAFAFA; --pc-highlight:#A84300; /* color.light.link */ }}
      .light svg {{ color:#141414 !important; }}
    </style></head><body>{cells}</body></html>"""
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1180, "height": 100})
        page.set_content(html, wait_until="networkidle")
        page.evaluate("document.fonts.ready")
        page.wait_for_timeout(500)
        page.screenshot(path=str(PREVIEW), full_page=True)
        browser.close()
    print(f"wrote {OUT}/*.svg and {PREVIEW}")


if __name__ == "__main__":
    main()
