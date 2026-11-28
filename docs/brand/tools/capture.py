"""Pathfinder / FaithTech brand discovery capture (E03.S1.T1).

Drives a real headless Chromium (the Pathfinder site is client-rendered, so a
plain HTTP fetch only returns the <title>) and records:

  * screenshots of the public screens at desktop (1440px) and phone (390px),
    in Pathfinder's dark (default) and light themes
  * CSS custom properties resolved on <html> in both themes
  * computed styles of key elements (headings, body, buttons, inputs, cards...)
  * the logo / favicon / illustration files the pages actually load
  * the visible copy of each page (for the voice & copy guide)
  * the stylesheet and JS bundle URLs, so they can be inspected for theme vars

Public pages only: no sign-in, no form submission, no account creation.
Request volume is kept small (one visit per page per viewport) and both
robots.txt files allow these paths (faithtech.com disallows only /p2/).

Run from anywhere (paths resolve from this file's location). Playwright is
pinned so the screenshots are reproducible: playwright 1.65.2 drives Chromium
revision 1255 (Chromium 159.0.8154.6).

    uv run --with playwright==1.65.2 playwright install chromium   # once
    uv run --with playwright==1.65.2 python docs/brand/tools/capture.py
    uv run --with pillow==11.0.0 python docs/brand/tools/redact_people.py  # ALWAYS, before committing

Curated outputs go to docs/brand/{screenshots,assets} (a relative --out is taken
relative to the repository root, not the current directory); raw JSON/text dumps
go to --scratch (default: a fresh temporary directory, printed at the end) and are
summarised by hand into docs/brand/pathfinder-brand-guide.md and tokens.json.
The screenshots contain real people: run redact_people.py after every capture.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import Page, sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[3]  # docs/brand/tools/capture.py -> repo root
PF = "https://pathfinder.faithtech.com"
FT = "https://www.faithtech.com"
THEME_KEY = "faithtech-pathfinder-theme"  # next-themes storageKey in Pathfinder's bundle
UA_NOTE = "PathCreators brand discovery (headless Chromium)"

VIEWPORTS = {"desktop": (1440, 900), "phone": (390, 844)}
MAX_SHOT_BYTES = 500 * 1024

# (slug, url, themes to capture, viewports, full_page)
PAGES = [
    ("pathfinder-signin", f"{PF}/auth", ["dark", "light"], ["desktop", "phone"], True),
    ("pathfinder-forgot-password", f"{PF}/forgot-password", ["dark"], ["desktop", "phone"], True),
    ("pathfinder-404", f"{PF}/this-page-does-not-exist", ["dark"], ["desktop"], True),
    ("faithtech-home", f"{FT}/", [None], ["desktop", "phone"], True),
    ("faithtech-create", f"{FT}/create", [None], ["desktop", "phone"], True),
    ("faithtech-about", f"{FT}/about", [None], ["desktop"], True),
    ("faithtech-styles", f"{FT}/admin/styles", [None], ["desktop"], True),
]

# Elements whose computed style we record (first match per selector).
STYLE_PROBES = {
    "html": "html",
    "body": "body",
    "h1": "h1",
    "h2": "h2",
    "h3": "h3",
    "p": "p",
    "a": "a",
    "label": "label",
    "input": "input",
    "button_primary": "button[type=submit], form button:not([type=button])",
    "button_any": "button",
    "card": "[class*='rounded-lg'][class*='border'], .card",
    "select_trigger": "button[role=combobox]",
    "text_link": "button.text-primary, a.text-primary",
    "eyebrow_label": ".u-text-style-l12, .u-text-style-l14, [class*=eyebrow]",
    "button_cta": ".btn_main_wrap, a[class*=btn_main]",
    "nav": "nav, header",
    "footer": "footer",
}
STYLE_PROPS = [
    "color", "background-color", "background-image", "font-family", "font-size",
    "font-weight", "line-height", "letter-spacing", "text-transform", "border-radius",
    "border-top-width", "border-top-color", "box-shadow", "padding-top", "padding-right",
    "padding-bottom", "padding-left", "height", "width", "gap",
]


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def dismiss_banners(page: Page) -> None:
    """Close a cookie/consent banner if one is shown (allowed by the brief)."""
    for label in ("Accept", "Accept all", "Got it", "I agree", "OK", "Close"):
        btn = page.get_by_role("button", name=re.compile(rf"^{label}$", re.I))
        try:
            if btn.count() and btn.first.is_visible():
                btn.first.click(timeout=1500)
                page.wait_for_timeout(300)
                return
        except Exception:
            pass


def settle(page: Page) -> None:
    try:
        page.wait_for_load_state("networkidle", timeout=20000)
    except Exception:
        pass
    # trigger lazy-loaded images on long marketing pages
    page.evaluate(
        """async () => { for (let y = 0; y < document.body.scrollHeight; y += 700) {
             window.scrollTo(0, y); await new Promise(r => setTimeout(r, 120)); }
           window.scrollTo(0, 0); }"""
    )
    page.wait_for_timeout(800)


def shot(page: Page, path: Path, full_page: bool) -> None:
    """JPEG screenshot kept under MAX_SHOT_BYTES (lower quality, then clip)."""
    for quality in (72, 60, 48, 38):
        data = page.screenshot(type="jpeg", quality=quality, full_page=full_page)
        if len(data) <= MAX_SHOT_BYTES:
            path.write_bytes(data)
            return
    vw, vh = page.viewport_size["width"], page.viewport_size["height"]
    for screens in (4, 3, 2, 1):
        data = page.screenshot(type="jpeg", quality=55, full_page=True,
                               clip={"x": 0, "y": 0, "width": vw, "height": vh * screens})
        if len(data) <= MAX_SHOT_BYTES:
            path.write_bytes(data)
            log(f"  (clipped {path.name} to {screens} screens)")
            return
    path.write_bytes(data)


def css_vars(page: Page) -> dict[str, str]:
    return page.evaluate(
        """() => {
          const names = new Set();
          for (const sheet of document.styleSheets) {
            let rules; try { rules = sheet.cssRules; } catch { continue; }
            const walk = rs => { for (const r of rs) {
              if (r.style) for (const n of r.style) if (n.startsWith('--') && !n.startsWith('--tw-')) names.add(n);
              if (r.cssRules) walk(r.cssRules); } };
            walk(rules);
          }
          const cs = getComputedStyle(document.documentElement);
          const out = {};
          for (const n of [...names].sort()) { const v = cs.getPropertyValue(n).trim(); if (v) out[n] = v; }
          return out;
        }"""
    )


def computed_styles(page: Page) -> dict[str, dict]:
    return page.evaluate(
        """([probes, props]) => {
          const out = {};
          for (const [key, sel] of Object.entries(probes)) {
            const el = [...document.querySelectorAll(sel)].find(e => e.getBoundingClientRect().width > 0);
            if (!el) continue;
            const cs = getComputedStyle(el);
            const rec = { selector: sel, tag: el.tagName.toLowerCase(),
                          class: (typeof el.className === 'string' ? el.className : '').slice(0, 300),
                          text: (el.innerText || '').trim().slice(0, 80) };
            for (const p of props) rec[p] = cs.getPropertyValue(p);
            out[key] = rec;
          }
          return out;
        }""",
        [STYLE_PROBES, STYLE_PROPS],
    )


def page_facts(page: Page) -> dict:
    return page.evaluate(
        """() => ({
          title: document.title,
          lang: document.documentElement.lang,
          htmlClass: document.documentElement.className,
          icons: [...document.querySelectorAll('link[rel*=icon]')].map(l => ({rel: l.rel, href: l.href})),
          stylesheets: [...document.querySelectorAll('link[rel=stylesheet]')].map(l => l.href),
          scripts: [...document.querySelectorAll('script[src]')].map(s => s.src),
          images: [...document.images].map(i => ({src: i.currentSrc || i.src, alt: i.alt,
                     w: Math.round(i.getBoundingClientRect().width), h: Math.round(i.getBoundingClientRect().height),
                     cls: (i.className || '').slice(0, 160)})),
          lucideIcons: [...new Set([...document.querySelectorAll('svg[class*=lucide]')]
                     .map(s => [...s.classList].find(c => c.startsWith('lucide-')) || 'lucide'))],
          inlineSvgCount: document.querySelectorAll('svg').length,
          fontsLoaded: [...document.fonts].filter(f => f.status === 'loaded')
                     .map(f => `${f.family} ${f.weight} ${f.style}`),
          headings: [...document.querySelectorAll('h1,h2,h3')].map(h => h.tagName + ': ' + h.innerText.trim()).slice(0, 60),
          buttons: [...document.querySelectorAll('button, a[class*=btn], a[class*=button]')]
                     .map(b => (b.innerText || b.getAttribute('aria-label') || '').trim()).filter(Boolean).slice(0, 60),
        })"""
    )


def bg_palette(page: Page) -> list[dict]:
    """Background colours weighted by painted area (px^2) - a measured palette."""
    return page.evaluate(
        """() => {
          const area = {};
          for (const el of document.querySelectorAll('body *')) {
            const cs = getComputedStyle(el);
            const bg = cs.backgroundColor;
            if (!bg || bg === 'rgba(0, 0, 0, 0)' || cs.visibility === 'hidden') continue;
            const r = el.getBoundingClientRect();
            const a = Math.round(r.width * r.height);
            if (a < 400) continue;
            const k = bg + ' | text ' + cs.color;
            area[k] = (area[k] || 0) + a;
          }
          return Object.entries(area).sort((x, y) => y[1] - x[1]).slice(0, 25)
                       .map(([k, a]) => ({ pair: k, area: a }));
        }"""
    )


def home_logo_svg(page: Page) -> str | None:
    """faithtech.com renders its logo as inline SVG inside the home link."""
    return page.evaluate(
        """() => { const s = document.querySelector('a[href="/"] svg, a[href="https://www.faithtech.com"] svg');
                   if (!s) return null; const c = s.cloneNode(true);
                   c.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
                   c.querySelectorAll('[clip-path]').forEach(n => n.removeAttribute('clip-path'));
                   return c.outerHTML; }"""
    )


def download(url: str, dest: Path) -> int | None:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA_NOTE})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = r.read()
        dest.write_bytes(data)
        return len(data)
    except Exception as exc:  # report, don't abort the run
        log(f"  ! download failed {url}: {exc}")
        return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/brand",
                    help="curated output dir; a relative path is relative to the repo root")
    ap.add_argument("--scratch", default=None, help="raw dump dir (default: a new temp dir)")
    ap.add_argument("--only", help="regex: capture only page slugs matching this")
    args = ap.parse_args()

    out = Path(args.out)
    if not out.is_absolute():
        out = REPO_ROOT / out
    shots_dir, assets_dir = out / "screenshots", out / "assets"
    scratch = Path(args.scratch) if args.scratch else Path(tempfile.mkdtemp(prefix="pc-brand-capture-"))
    for d in (shots_dir, assets_dir, scratch):
        d.mkdir(parents=True, exist_ok=True)

    report: dict = {"pages": {}, "assets_seen": set()}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for slug, url, themes, vps, full in PAGES:
            if args.only and not re.search(args.only, slug):
                continue
            for theme in themes:
                for vp in vps:
                    w, h = VIEWPORTS[vp]
                    ctx = browser.new_context(viewport={"width": w, "height": h},
                                              device_scale_factor=1, locale="en-US",
                                              color_scheme="dark" if theme == "dark" else "light")
                    if theme:
                        ctx.add_init_script(f"try{{localStorage.setItem('{THEME_KEY}','{theme}')}}catch(e){{}}")
                    page = ctx.new_page()
                    seen: list[str] = []
                    page.on("response", lambda r, s=seen: s.append(r.url)
                            if r.request.resource_type in ("image", "font", "stylesheet", "media") else None)
                    name = f"{slug}{'-' + theme if theme else ''}-{vp}"
                    log(f"> {name}  {url}")
                    page.goto(url, wait_until="domcontentloaded", timeout=45000)
                    settle(page)
                    dismiss_banners(page)
                    shot(page, shots_dir / f"{name}.jpg", full)
                    rec = {"url": url, "final_url": page.url, "theme": theme, "viewport": [w, h],
                           "facts": page_facts(page), "styles": computed_styles(page),
                           "resources": sorted(set(seen))}
                    if vp == "desktop":
                        rec["css_vars"] = css_vars(page)
                        rec["bg_palette"] = bg_palette(page)
                        (scratch / f"{name}.txt").write_text(page.inner_text("body"))
                        if slug == "faithtech-home":
                            svg = home_logo_svg(page)
                            if svg:
                                (assets_dir / "faithtech__mark-inline.svg").write_text(svg)
                    # Pathfinder sign-in: component crops + sign-up view (toggle only, no submit)
                    if slug == "pathfinder-signin" and vp == "desktop":
                        form = page.locator("form").first
                        if form.count():
                            form.locator("xpath=..").screenshot(
                                path=str(shots_dir / f"component-signin-card-{theme}.png"))
                        page.get_by_role("button", name="Sign up", exact=True).click()
                        page.wait_for_timeout(600)
                        shot(page, shots_dir / f"pathfinder-signup-{theme}-desktop.jpg", True)
                        (scratch / f"pathfinder-signup-{theme}.txt").write_text(page.inner_text("body"))
                        # open the language picker to show the dropdown component
                        page.get_by_role("button", name="Sign in", exact=True).click()
                        page.wait_for_timeout(400)
                        combo = page.locator("button[role=combobox]").first
                        if combo.count():
                            combo.click()
                            page.wait_for_timeout(400)
                            box = combo.bounding_box()
                            page.screenshot(path=str(shots_dir / f"component-language-menu-{theme}.png"),
                                            clip={"x": box["x"] + box["width"] - 360, "y": box["y"] - 16,
                                                  "width": 380, "height": 240})
                            page.keyboard.press("Escape")
                        # keyboard focus ring on the email field (focus only; nothing is typed)
                        email = page.locator("input#email")
                        if email.count():
                            page.reload(wait_until="networkidle")  # clean state, keyboard modality
                            page.keyboard.press("Tab")  # language picker
                            page.keyboard.press("Tab")  # email field -> :focus-visible ring
                            page.wait_for_timeout(250)
                            eb = email.bounding_box()
                            page.screenshot(path=str(shots_dir / f"component-focus-ring-{theme}.png"),
                                            clip={"x": eb["x"] - 16, "y": eb["y"] - 40,
                                                  "width": eb["width"] + 32, "height": eb["height"] + 64})
                            rec["focus_style"] = email.evaluate(
                                "e => { const s = getComputedStyle(e); return {boxShadow: s.boxShadow, "
                                "outline: s.outline, borderColor: s.borderColor}; }")
                    report["pages"][name] = rec
                    report["assets_seen"].update(seen)
                    ctx.close()
        browser.close()

    # Brand files referenced by Pathfinder's public JS bundle but only shown
    # behind sign-in (dashboard illustration, tile motif) plus the og:image.
    explicit = [
        f"{PF}/assets/Create_Cycle-BXjWdjWQ.svg",
        f"{PF}/assets/Create_Cycle_light-BRj99zuB.svg",
        f"{PF}/assets/faithtech-tile-arrow-DTe2o7nj.png",
        "https://faithtech-pathfinder.lovable.app/__l5e/assets-v1/"
        "a426fb53-07df-4c51-939d-2fa5dd9bb334/pathfinder-social-preview.jpg",
    ]
    for rec in report["pages"].values():
        explicit += [i["href"] for i in rec["facts"]["icons"]]

    # Download the brand-relevant files the pages actually loaded.
    wanted = re.compile(r"(logo|favicon|tile-arrow|Create_Cycle|Frame%20106|social-preview|"
                        r"NoiGrotesk|\.ico$)", re.I)
    manifest = []
    brand_hosts = ("pathfinder.faithtech.com", "faithtech-pathfinder.lovable.app",
                   "www.faithtech.com", "cdn.prod.website-files.com")
    for u in sorted(set(report["assets_seen"]) | set(explicit) | {f"{PF}/favicon.ico"}):
        if not wanted.search(u) or urlparse(u).netloc not in brand_hosts:
            continue
        fname = Path(urlparse(u).path).name.replace("%20", "-")
        host = urlparse(u).netloc.replace("www.", "")
        prefix = "pathfinder" if "pathfinder" in host else "faithtech"
        fname = re.sub(r"^[0-9a-f]{24}_", "", fname)  # strip Webflow asset-id prefix
        dest = assets_dir / ("fonts-ref" if fname.endswith((".woff2", ".ttf", ".otf")) else "") / f"{prefix}__{fname}"
        if dest.parent.name == "fonts-ref":
            # fonts are licensed: record the reference only, never redistribute the file
            manifest.append({"url": u, "file": None, "note": "font reference only (not downloaded)"})
            continue
        size = download(u, dest)
        manifest.append({"url": u, "file": str(dest), "bytes": size})
    report["assets_seen"] = sorted(report["assets_seen"])
    report["downloads"] = manifest
    (scratch / "capture.json").write_text(json.dumps(report, indent=2))
    log(f"done: {len(report['pages'])} captures; raw dump at {scratch / 'capture.json'}")


if __name__ == "__main__":
    main()
