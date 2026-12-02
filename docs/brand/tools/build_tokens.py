"""Build docs/brand/tokens.json and docs/brand/tokens.css from the curated brand-discovery
findings (E03.S1.T1), and check the theme against WCAG 2.1 AA.

The values below were read from Pathfinder's and faithtech.com's live CSS/assets on
2026-11-28 by docs/brand/tools/capture.py (plus manual inspection of the same
bundles). Each token carries its source URL and a confidence level:

  high   - read directly from a CSS custom property, stylesheet rule or asset file
  medium - measured from a computed style or a screenshot
  low    - inferred / proposed by us (not yet in Pathfinder) -> needs FaithTech sign-off

Where Pathfinder's own value fails WCAG 2.1 AA (NFR-10) we keep the captured value
under `source.*` and put an adjusted value in the semantic theme, flagged with
`"adjusted": true` and the reason, so FaithTech can confirm or correct it (T2).

Outputs (all generated; never edit them by hand):

  tokens.json  W3C design tokens (DTCG style): raw `source.*` + semantic `color.dark|light`
  tokens.css   shadcn/ui CSS variables: every semantic colour as an `H S% L%` triplet
               (`H S% L% / A` when it has alpha). Dark is the default: `:root, .dark`
               hold the dark theme and `.light` the light theme (see the guide, §4.5).
  pathfinder-brand-guide.md  the blocks between `<!-- generated:NAME:start -->` and
               `<!-- generated:NAME:end -->` (contrast numbers, A1-A11 table).

Contrast is measured on what a browser paints: a colour with alpha is composited over
its real background (a translucent background over the theme `background`, then the
foreground over that) before the WCAG ratio is computed.

Run from anywhere (stdlib only):

    python3 docs/brand/tools/build_tokens.py          # write all outputs, print contrast report
    python3 docs/brand/tools/build_tokens.py --check  # exit 1 if any output is stale or any AA pair fails
"""

from __future__ import annotations

import argparse
import colorsys
import json
import re
import sys
from pathlib import Path

CAPTURED = "2026-11-28"
BRAND = Path(__file__).resolve().parent.parent
GUIDE = BRAND / "pathfinder-brand-guide.md"

# --- sources --------------------------------------------------------------------
PF = "https://pathfinder.faithtech.com"
PF_CSS = f"{PF}/assets/index-lDQctHNh.css"          # hashed name: re-discover with capture.py
PF_JS = f"{PF}/assets/index-DnrKP8DP.js"
PF_AUTH = f"{PF}/auth"
PF_CYCLE = f"{PF}/assets/Create_Cycle-BXjWdjWQ.svg"
FT_CSS = ("https://cdn.prod.website-files.com/68cae626f11482f01718b55c/css/"
          "faithtech-v2.webflow.shared.3f1ea8d5c.css")
FT_HOME = "https://www.faithtech.com/"
FT_STYLES = "https://www.faithtech.com/admin/styles"
OURS = "docs/brand/pathfinder-brand-guide.md#accessibility-adjustments"


# --- colour maths (sRGB, WCAG 2.1) ---------------------------------------------------
def rgba(hex_: str) -> tuple[float, float, float, float]:
    """'#RRGGBB' or '#RRGGBBAA' -> (r, g, b, a) in 0..1."""
    h = hex_.lstrip("#")
    if len(h) not in (6, 8):
        raise ValueError(f"bad colour {hex_!r}")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    a = int(h[6:8], 16) / 255 if len(h) == 8 else 1.0
    return r, g, b, a


def to_hex(r: float, g: float, b: float) -> str:
    return "#" + "".join(f"{round(x * 255):02X}" for x in (r, g, b))


def over(fg: str, bg: str) -> str:
    """Composite `fg` (may have alpha) over `bg` (may have alpha; then over black is wrong,
    so callers composite bg first). Returns an opaque '#RRGGBB'."""
    fr, fg_, fb, fa = rgba(fg)
    br, bg_, bb, ba = rgba(bg)
    if ba < 1:
        raise ValueError(f"background {bg} must be opaque; composite it over the page first")
    return to_hex(*(fa * f + (1 - fa) * b for f, b in ((fr, br), (fg_, bg_), (fb, bb))))


def with_alpha(hex_: str, alpha: float) -> str:
    """Apply a Tailwind opacity modifier (`bg-x/90`) to a colour."""
    r, g, b, a = rgba(hex_)
    return to_hex(r, g, b) + f"{round(a * alpha * 255):02X}"


def lum(hex_: str) -> float:
    r, g, b, a = rgba(hex_)
    assert a == 1, f"luminance of translucent {hex_}: composite it first"
    ch = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in (r, g, b)]
    return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]


def contrast(fg: str, bg: str, page: str = "#FFFFFF") -> float:
    """WCAG ratio of `fg` painted on `bg`, which sits on `page`. Alpha is composited."""
    bg_solid = over(bg, page) if rgba(bg)[3] < 1 else bg[:7]
    fg_solid = over(fg, bg_solid)
    la, lb = sorted((lum(fg_solid), lum(bg_solid)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def cr(fg: str, bg: str, page: str = "#FFFFFF") -> str:
    return f"{contrast(fg, bg, page):.2f}:1"


def hsl_triplet(hex_: str) -> str:
    """'#RRGGBB[AA]' -> shadcn triplet 'H S% L%' (+ ' / A' when translucent), 1 decimal."""
    r, g, b, a = rgba(hex_)
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    n = lambda x: f"{round(x, 1):g}"  # noqa: E731
    out = f"{n(h * 360)} {n(s * 100)}% {n(l * 100)}%"
    return out + (f" / {round(a, 2):g}" if a < 1 else "")


def triplet_hex(triplet: str) -> str:
    """Inverse of hsl_triplet (alpha dropped), used to prove the CSS paints the token's colour."""
    m = re.fullmatch(r"([\d.]+) ([\d.]+)% ([\d.]+)%(?: / [\d.]+)?", triplet)
    h, s, l = (float(x) for x in m.groups())
    return to_hex(*colorsys.hls_to_rgb(h / 360, l / 100, s / 100))


# --- token helpers ---------------------------------------------------------------------
def tok(value, type_, desc, source, confidence, **extra):
    ext = {"source": source, "confidence": confidence}
    ext.update(extra)
    return {"$value": value, "$type": type_, "$description": desc,
            "$extensions": {"org.pathcreators.brand": ext}}


def c(value, desc, source, confidence="high", **extra):
    return tok(value, "color", desc, source, confidence, **extra)


def ref(path: str) -> str:
    return "{" + path + "}"


# --- raw captured palettes (never edited for a11y; these are the facts) ----------
pf_dark = {  # :root in Pathfinder CSS (dark is the default theme, next-themes defaultTheme="dark")
    "background": ("#000000", "0 0% 0%"),
    "foreground": ("#FFFFFF", "0 0% 100%"),
    "card": ("#141414", "0 0% 8%"),
    "card-foreground": ("#FFFFFF", "0 0% 100%"),
    "popover": ("#141414", "0 0% 8%"),
    "popover-foreground": ("#FFFFFF", "0 0% 100%"),
    "primary": ("#FFF538", "57 100% 61%"),
    "primary-foreground": ("#000000", "0 0% 0%"),
    "secondary": ("#242424", "0 0% 14%"),
    "secondary-foreground": ("#FFFFFF", "0 0% 100%"),
    "muted": ("#242424", "0 0% 14%"),
    "muted-foreground": ("#A3A3A3", "0 0% 64%"),
    "accent": ("#FFD900", "51 100% 50%"),
    "accent-foreground": ("#000000", "0 0% 0%"),
    "destructive": ("#EF4343", "0 84% 60%"),
    "destructive-foreground": ("#FFFFFF", "0 0% 100%"),
    "border": ("#FFFFFF26", "0 0% 100% / .15"),
    "input": ("#FFFFFF26", "0 0% 100% / .15"),
    "ring": ("#FFF538", "57 100% 61%"),
    "sidebar-background": ("#0A0A0A", "0 0% 4%"),
    "sidebar-accent": ("#242424", "0 0% 14%"),
    "sidebar-border": ("#FFFFFF1A", "0 0% 100% / .1"),
    "grid-dot": ("#FFFFFF38", "0 0% 100% / .22"),
}
pf_light = {  # .light in Pathfinder CSS
    "background": ("#FAFAFA", "0 0% 98%"),
    "foreground": ("#141414", "0 0% 8%"),
    "card": ("#FFFFFF", "0 0% 100%"),
    "card-foreground": ("#141414", "0 0% 8%"),
    "popover": ("#FFFFFF", "0 0% 100%"),
    "popover-foreground": ("#141414", "0 0% 8%"),
    "primary": ("#EB6600", "26 100% 46%"),
    "primary-foreground": ("#000000", "0 0% 0%"),
    "primary-text": ("#C75000", "24 100% 39%"),
    "secondary": ("#E8E8E8", "0 0% 91%"),
    "secondary-foreground": ("#141414", "0 0% 8%"),
    "muted": ("#EDEDED", "0 0% 93%"),
    "muted-foreground": ("#575757", "0 0% 34%"),
    "accent": ("#FFD900", "51 100% 50%"),
    "accent-foreground": ("#0D0D0D", "0 0% 5%"),
    "destructive": ("#B81E1E", "0 72% 42%"),
    "destructive-foreground": ("#FFFFFF", "0 0% 100%"),
    "border": ("#0000003D", "0 0% 0% / .24"),
    "input": ("#00000047", "0 0% 0% / .28"),
    "ring": ("#EB6600", "26 100% 46%"),
    "sidebar-background": ("#F5F5F5", "0 0% 96%"),
    "sidebar-accent": ("#E3E3E3", "0 0% 89%"),
    "sidebar-border": ("#00000033", "0 0% 0% / .2"),
    "grid-dot": ("#00000033", "0 0% 0% / .2"),
}
ft_brand = {  # :root in faithtech.com Webflow CSS
    "dark": ("#16160C", "--swatch--dark; body text, logo ink"),
    "light": ("#FFFFFF", "--swatch--light"),
    "brand-lime": ("#C6FB50", "--swatch--brand (declared, not prominent on the pages captured)"),
    "yellow-100": ("#FFF737", "--brand--yellow-100; CTA panels, tile-arrow tile"),
    "yellow-200": ("#FFD700", "--brand--yellow-200 (CSS 'gold'); large panels"),
    "orange-100": ("#FFB300", "--brand--orange-100; favicon tile"),
    "orange-200": ("#F05228", "--brand--orange-200"),
    "blue-100": ("#8ADFFF", "--brand--blue-100; icon tiles on /create"),
    "blue-200": ("#1D8FB9", "--brand--blue-200; /create hero, 'Create' tags"),
    "green-100": ("#BAE386", "--brand--green-100"),
    "green-200": ("#32A432", "--brand--green-200"),
    "grey-100": ("#F5F0F0", "--brand--grey-100; warm off-white section background"),
    "grey-200": ("#E9E7E4", "--brand--grey-200"),
    "grey-300": ("#E4E0D8", "--brand--grey-300; primary button background"),
    "grey-400": ("#CDCDCD", "--brand--grey-400"),
    "grey-500": ("#C6C5BB", "--brand--grey-500"),
}
cycle = {  # fills in Create_Cycle-BXjWdjWQ.svg (the 4D 'Create Cycle' diagram on the dashboard)
    "lament": ("#F9ED24", "#FED900", "Lament (01): 'We patiently refuse to rush past pain.'"),
    "discern": ("#F05323", "#FCB415", "Discern (02): 'We seek God's wisdom before choosing a response.'"),
    "build": ("#2BA649", "#BAD983", "Build (03): 'We faithfully build in dependence on the Spirit.'"),
    "steward": ("#0D8FBB", "#8ED8F8", "Steward (04): 'We take responsibility for what we release.'"),
}

PD, PL = {k: v for k, (v, _) in pf_dark.items()}, {k: v for k, (v, _) in pf_light.items()}

# --- PathCreators adjustments and proposals (values in one place; ratios are computed) ---
DARK_INPUT = "#7A7A7A"      # form-field border, dark (A3)
LIGHT_INPUT = "#808080"     # form-field border, light (A4)
LIGHT_LINK = "#A84300"      # link / eyebrow text, light (A1)
LIGHT_RING = "#C75000"      # focus ring, light (A10) = Pathfinder's own --primary-text
DARK_CHART = ["#FFD900", "#8ADFFF", "#32A432", "#F05228", "#A3A3A3"]
LIGHT_CHART = ["#8A6100", "#16708F", "#1F7A1F", "#C75000", "#575757"]
CHART_NAMES = ["yellow", "blue", "green", "orange", "neutral grey"]

# UI/UX foundations (X-10 WP-0): light-theme brand parity. Pathfinder's light theme paints its
# highlights, links and active nav orange (#EB6600 / #C75000 / #A84300); next to the yellow CTA
# that reads as a second brand. PathCreators keeps one colour moment: the yellow CTA. Light
# highlights and links use the ink colour; the focus ring stays #C75000 (A10, needs 3:1).
LIGHT_INK = "#141414"
LIGHT_BORDER = "#0000001A"  # 10% black: a hairline, as in Linear/Vercel (decorative, no AA need)

# Neutral roles (both themes). Alpha values work on any surface (page, card, dialog).
NEUTRALS = {
    #  name             dark          light        note
    "surface": ("#0A0A0A", "#FFFFFF", "e0 panel one step above the canvas (tables, page sections)."),
    "surface-raised": ("#171717", "#FFFFFF", "e1-e3 surfaces: menus, popovers, toasts, dialogs, sheets."),
    "hover": ("#FFFFFF14", "#0000000D", "Neutral hover/pressed fill for quiet controls (ghost, outline, "
                                        "secondary, menu items, table rows). Never yellow."),
    "subtle": ("#FFFFFF0A", "#00000008", "Quiet neutral fill: table header, code block, segmented track."),
    "border-strong": ("#FFFFFF2E", "#00000029", "Border of raised surfaces (e1-e3) and outline buttons. "
                                                "Decorative; form fields use `input`."),
    "scrim": ("#000000B8", "#00000073", "Modal backdrop behind dialogs and sheets: dark in BOTH themes."),
    "shadow-color": ("#000000A3", "#0000001F", "Colour of the e1-e3 elevation shadows."),
}

# Semantic status roles: solid (= the existing token + -foreground), subtle background, subtle
# foreground (text and icon on the subtle background) and border. (dark, light)
STATUS = {
    "success": {"subtle": ("#32A43224", "#1F7A1F14"), "subtle-foreground": ("#5FCB5F", "#1A661A"),
                "border": ("#32A43266", "#1F7A1F4D")},
    "warning": {"subtle": ("#FFB30021", "#FFB30026"), "subtle-foreground": ("#FFC54D", "#7A4A00"),
                "border": ("#FFB30061", "#D18F0080")},
    "info": {"subtle": ("#8ADFFF1F", "#16708F14"), "subtle-foreground": ("#8ADFFF", "#125C75"),
             "border": ("#8ADFFF59", "#16708F4D")},
    "destructive": {"subtle": ("#EF434324", "#B81E1E12"), "subtle-foreground": ("#FF8080", "#9E1A1A"),
                    "border": ("#EF434366", "#B81E1E4D")},
}


def add_foundation_roles(theme: dict, i: int, proposed) -> None:
    """Neutral and status roles from X-10 WP-0 (i = 0 dark, 1 light). Same order in both themes."""
    for name, values in NEUTRALS.items():
        theme[name] = proposed(values[i], values[2])
    for status, roles in STATUS.items():
        theme[f"{status}-subtle"] = proposed(
            roles["subtle"][i], f"subtle {status} background (tinted alerts, badges); text on it is "
                                f"`{status}-subtle-foreground`.")
        theme[f"{status}-subtle-foreground"] = proposed(
            roles["subtle-foreground"][i], f"{status} text and icon on `{status}-subtle`, the page or a card.")
        theme[f"{status}-border"] = proposed(
            roles["border"][i], f"1px border of a subtle {status} surface (decorative).")


def build() -> dict:
    src = {
        "pathfinder": {
            "$description": "Raw shadcn/ui CSS variables from Pathfinder (HSL in source; hex here).",
            "dark": {k: c(v, f"Pathfinder dark `--{k}: {h}`", PF_CSS) for k, (v, h) in pf_dark.items()},
            "light": {k: c(v, f"Pathfinder light `.light --{k}: {h}`", PF_CSS) for k, (v, h) in pf_light.items()},
        },
        "faithtech": {
            "$description": "faithtech.com brand swatches (Webflow variables).",
            **{k: c(v, d, FT_CSS) for k, (v, d) in ft_brand.items()},
        },
        "createCycle": {
            "$description": "Phase colours of the Create Cycle (4D) illustration. Use for phase markers only.",
            **{k: {"stroke": c(a, d + " Arc colour.", PF_CYCLE),
                   "tile": c(t, d + " Icon-tile colour.", PF_CYCLE)} for k, (a, t, d) in cycle.items()},
        },
    }

    D, L = "source.pathfinder.dark.", "source.pathfinder.light."

    def same(theme_prefix, key, note=""):
        return c(ref(theme_prefix + key), f"= Pathfinder `--{key}`. {note}".strip(), PF_CSS)

    def alias(path, note):
        return c(ref(path), note, OURS, "low")

    def adj(value, was, reason, confidence="low"):
        return c(value, f"ADJUSTED from Pathfinder {was}: {reason}", OURS, confidence,
                 adjusted=True, pathfinderValue=was)

    def proposed(value, note, source=OURS):
        return c(value, f"PROPOSED (not in Pathfinder): {note}", source, "low")

    keys = ["background", "foreground", "card", "card-foreground", "popover", "popover-foreground",
            "primary", "primary-foreground", "secondary", "secondary-foreground", "muted",
            "muted-foreground", "accent", "accent-foreground", "destructive", "border", "ring"]

    # ---------------- dark (default) ----------------
    dark = {k: same(D, k) for k in keys}
    dark["accent"] = same(D, "accent", "Main call-to-action fill: Pathfinder's default <Button> is bg-accent, not bg-primary.")
    dark["primary"] = same(D, "primary", "Highlights, badges, the 'current' stat cell. Not the main button fill.")
    dark["link"] = same(D, "primary", "Text links and eyebrows (Pathfinder uses text-primary; we use text-link "
                        "so the light theme can differ).")
    dark["destructive-foreground"] = adj(
        "#000000", "#FFFFFF",
        f"white on #EF4343 is {cr('#FFFFFF', '#EF4343')} (fails AA text); black is {cr('#000000', '#EF4343')}.")
    dark["input"] = adj(
        DARK_INPUT, "#FFFFFF26 (white 15%)",
        f"form-field borders need 3:1 against adjacent colours (WCAG 1.4.11); 15% white on #000 paints "
        f"{over('#FFFFFF26', '#000000')} = {cr('#FFFFFF26', '#000000', '#000000')}. {DARK_INPUT} is "
        f"{cr(DARK_INPUT, '#000000')} on #000, {cr(DARK_INPUT, PD['card'])} on card, "
        f"{cr(DARK_INPUT, PD['muted'])} on muted. Decorative `border` is unchanged.")
    dark["success"] = c(ref("source.faithtech.green-200"),
                        f"PROPOSED: FaithTech green-200; {cr('#32A432', '#000000')} on #000 as text or icon.",
                        FT_CSS, "low")
    dark["success-foreground"] = proposed("#000000", f"text on a success fill ({cr('#000000', '#32A432')}).")
    dark["warning"] = c(ref("source.faithtech.orange-100"),
                        "PROPOSED: FaithTech orange-100. Fill only, with `warning-foreground` text; never "
                        "`text-warning` (forbidden as text in both themes so components behave the same).",
                        FT_CSS, "low")
    dark["warning-foreground"] = proposed("#000000", f"text on a warning fill ({cr('#000000', '#FFB300')}).")
    dark["info"] = c("#8ADFFF", f"PROPOSED: FaithTech blue-100 (blue-200 #1D8FB9 is only "
                     f"{cr('#1D8FB9', '#000000')} on #000 and too dark on card).", FT_CSS, "low")
    dark["info-foreground"] = proposed("#000000", f"text on an info fill ({cr('#000000', '#8ADFFF')}).")
    dark["grid-dot"] = same(D, "grid-dot", "Dotted 48px 'technical grid' page backdrop.")
    dark["sidebar-background"] = same(D, "sidebar-background")
    dark["sidebar-foreground"] = alias("color.dark.foreground", "Sidebar text (= foreground).")
    dark["sidebar-primary"] = alias("color.dark.primary", "Sidebar active/brand fill (= primary).")
    dark["sidebar-primary-foreground"] = alias("color.dark.primary-foreground", "Text on sidebar-primary.")
    dark["sidebar-accent"] = same(D, "sidebar-accent", "Sidebar hover/selected item.")
    dark["sidebar-accent-foreground"] = alias("color.dark.foreground", "Text on sidebar-accent.")
    dark["sidebar-border"] = same(D, "sidebar-border", "Decorative divider (no contrast requirement).")
    dark["sidebar-ring"] = alias("color.dark.ring", "Focus ring inside the sidebar (= ring).")
    for i, (v, nm) in enumerate(zip(DARK_CHART, CHART_NAMES), 1):
        dark[f"chart-{i}"] = proposed(v, f"chart series {i} ({nm}, FaithTech palette); >= 3:1 on background "
                                         f"and card (WCAG 1.4.11). Label series too; never colour alone.",
                                      FT_CSS if i < 5 else OURS)
    add_foundation_roles(dark, 0, proposed)

    # ---------------- light ----------------
    light = {k: same(L, k) for k in keys}
    light["accent"] = same(L, "accent", "Main call-to-action fill (same yellow as dark theme).")
    light["primary"] = same(L, "primary", f"Fills and decoration only (badges, 'current' stat cell with "
                            f"black text {cr('#000000', '#EB6600')}). As text it is "
                            f"{cr('#EB6600', '#FAFAFA')} on #FAFAFA: NOT for text; use `link`.")
    light["ring"] = adj(
        LIGHT_RING, "--ring #EB6600",
        f"#EB6600 is {cr('#EB6600', '#FAFAFA')} on #FAFAFA but {cr('#EB6600', PL['muted'])} on muted and "
        f"{cr('#EB6600', PL['secondary'])} on secondary (WCAG 1.4.11 needs 3:1). {LIGHT_RING} (Pathfinder's own "
        f"--primary-text) is {cr(LIGHT_RING, '#FAFAFA')} / {cr(LIGHT_RING, PL['muted'])} / "
        f"{cr(LIGHT_RING, PL['secondary'])}.")
    light["link"] = adj(
        LIGHT_LINK, "--primary-text #C75000",
        f"12-14px link text at #C75000 is {cr('#C75000', '#FAFAFA')} on #FAFAFA (fails AA 4.5:1). {LIGHT_LINK} is "
        f"{cr(LIGHT_LINK, '#FAFAFA')} on background, {cr(LIGHT_LINK, PL['muted'])} on muted, "
        f"{cr(LIGHT_LINK, PL['secondary'])} on secondary. Also used for eyebrows.")
    light["destructive-foreground"] = same(L, "destructive-foreground")
    light["input"] = adj(
        LIGHT_INPUT, "#00000047 (black 28%)",
        f"form-field borders need 3:1 (WCAG 1.4.11); 28% black on #FAFAFA paints "
        f"{over('#00000047', '#FAFAFA')} = {cr('#00000047', '#FAFAFA', '#FAFAFA')}. {LIGHT_INPUT} is "
        f"{cr(LIGHT_INPUT, '#FAFAFA')} on background, {cr(LIGHT_INPUT, PL['secondary'])} on secondary.")
    light["success"] = proposed("#1F7A1F", f"darkened FaithTech green-200 for AA text on light (green-200 "
                                f"#32A432 is only {cr('#32A432', '#FAFAFA')}).")
    light["success-foreground"] = proposed("#FFFFFF", f"text on a success fill ({cr('#FFFFFF', '#1F7A1F')}).")
    light["warning"] = c(ref("source.faithtech.orange-100"),
                         f"PROPOSED: fill only, with `warning-foreground` text. FORBIDDEN as text or as a "
                         f"standalone icon: {cr('#FFB300', '#FAFAFA')} on #FAFAFA.", FT_CSS, "low")
    light["warning-foreground"] = proposed("#0D0D0D", f"text on a warning fill ({cr('#0D0D0D', '#FFB300')}).")
    light["info"] = proposed("#16708F", "darkened FaithTech blue-200 for AA text on light.")
    light["info-foreground"] = proposed("#FFFFFF", f"text on an info fill ({cr('#FFFFFF', '#16708F')}).")
    light["grid-dot"] = same(L, "grid-dot", "Dotted 48px 'technical grid' page backdrop.")
    light["sidebar-background"] = same(L, "sidebar-background")
    light["sidebar-foreground"] = alias("color.light.foreground", "Sidebar text (= foreground).")
    light["sidebar-primary"] = alias("color.light.primary", "Sidebar active/brand fill (= primary).")
    light["sidebar-primary-foreground"] = alias("color.light.primary-foreground", "Text on sidebar-primary.")
    light["sidebar-accent"] = same(L, "sidebar-accent", "Sidebar hover/selected item.")
    light["sidebar-accent-foreground"] = alias("color.light.foreground", "Text on sidebar-accent.")
    light["sidebar-border"] = same(L, "sidebar-border", "Decorative divider (no contrast requirement).")
    light["sidebar-ring"] = alias("color.light.ring", "Focus ring inside the sidebar (= ring).")
    for i, (v, nm) in enumerate(zip(LIGHT_CHART, CHART_NAMES), 1):
        light[f"chart-{i}"] = proposed(v, f"chart series {i} ({nm}, darkened for light); >= 3:1 on background "
                                          f"and card (WCAG 1.4.11). Label series too; never colour alone.")
    add_foundation_roles(light, 1, proposed)

    # Brand parity (X-10 WP-0): one colour moment in light, the yellow CTA. No orange/brown.
    light["primary"] = adj(
        LIGHT_INK, "--primary #EB6600",
        f"orange highlights next to the yellow CTA read as a second brand. Ink fills (badges, checkbox, "
        f"progress, active nav underline) with white text ({cr('#FFFFFF', LIGHT_INK)}); "
        f"{cr(LIGHT_INK, '#FAFAFA')} on background, so it is also safe as text.")
    light["primary-foreground"] = adj("#FFFFFF", "#000000", "text on the ink `primary` fill.")
    light["link"] = adj(
        LIGHT_INK, "--primary-text #C75000 (A1 used #A84300)",
        f"links are ink text with an underline (as Vercel and Stripe docs do): {cr(LIGHT_INK, '#FAFAFA')} on "
        f"background, {cr(LIGHT_INK, PL['muted'])} on muted. The underline, not a colour, marks them (1.4.1).")
    light["border"] = adj(
        LIGHT_BORDER, "--border #0000003D (black 24%)",
        f"a hairline: 24% black painted {over('#0000003D', '#FAFAFA')}, heavy next to modern UI. "
        f"{LIGHT_BORDER} paints {over(LIGHT_BORDER, '#FAFAFA')}. Decorative only; form fields keep `input` (A4).")

    font = {
        "display": tok(["Noi Grotesk", "Plus Jakarta Sans Variable", "Plus Jakarta Sans", "sans-serif"],
                       "fontFamily", "Headings (h1-h6, .font-display). Pathfinder self-hosts Noi Grotesk Medium "
                       "(500 only) as /assets/NoiGrotesk-Medium-*.woff2; faithtech.com loads 400/500/600. "
                       "Commercial typeface: licence for PathCreators UNCONFIRMED (T2). Fallback Plus Jakarta "
                       "Sans is OFL (bundled in Pathfinder via @fontsource).", PF_CSS, "high"),
        "body": tok(["Inter Variable", "Inter", "system-ui", "sans-serif"], "fontFamily",
                    "Body/UI text. Inter Variable 100-900 via @fontsource (OFL). faithtech.com uses Inter too.",
                    PF_CSS, "high"),
        "accent": tok(["Avril", "Palatino Linotype", "serif"], "fontFamily",
                      "faithtech.com only: accent glyph swaps inside headlines (e.g. the 'u' in 'community'). "
                      "Not used in Pathfinder. Do not use until FaithTech confirms.", FT_CSS, "medium"),
        "mono": tok(["ui-monospace", "SFMono-Regular", "Menlo", "Monaco", "Consolas", "Liberation Mono",
                     "Courier New", "monospace"], "fontFamily",
                    "Tailwind default mono stack present in Pathfinder CSS; use for commands and code.",
                    PF_CSS, "high"),
    }
    weight = {
        "regular": tok(400, "fontWeight", "Body text.", PF_CSS, "high"),
        "medium": tok(500, "fontWeight", "Labels, buttons, ALL display headings (Pathfinder forces 500 on h1-h6).",
                      PF_CSS, "high"),
        "semibold": tok(600, "fontWeight", "Badges; faithtech.com labels.", PF_CSS, "high"),
        "bold": tok(700, "fontWeight", "Eyebrows (`text-xs font-bold`) and emphasised numbers.", PF_JS, "high"),
    }
    sizes = [("xs", "0.75rem", "1rem"), ("sm", "0.875rem", "1.25rem"), ("base", "1rem", "1.5rem"),
             ("lg", "1.125rem", "1.75rem"), ("xl", "1.25rem", "1.75rem"), ("2xl", "1.5rem", "2rem"),
             ("3xl", "1.875rem", "2.25rem"), ("4xl", "2.25rem", "2.5rem"), ("5xl", "3rem", "1"),
             ("6xl", "3.75rem", "1")]
    size = {k: tok(s, "dimension", f"Tailwind text-{k} (paired line-height {lh}).", PF_CSS, "high")
            for k, s, lh in sizes}
    leading = {k: tok(lh if lh != "1" else 1, "dimension" if lh != "1" else "number",
                      f"Line height paired with text-{k}.", PF_CSS, "high") for k, s, lh in sizes}
    leading["display"] = tok(0.98, "number", "Dashboard hero h1 (`leading-[0.98]`).", PF_JS, "high")
    leading["relaxed"] = tok(1.625, "number", "Hero intro paragraph (`leading-relaxed`).", PF_JS, "high")
    tracking = {
        "normal": tok("0em", "dimension", "Pathfinder headings and body use letter-spacing 0.", PF_CSS, "high"),
        "tight": tok("-0.025em", "dimension", "shadcn CardTitle `tracking-tight`.", PF_CSS, "high"),
        "faithtech-tight": tok("-0.03em", "dimension", "faithtech.com default heading/body tracking "
                               "(computed -2.4px at 80px).", FT_CSS, "high"),
        "label": tok("0.06em", "dimension", "faithtech.com uppercase labels.", FT_CSS, "high"),
    }

    def tstyle(family, sz, wt, lh, desc, src=PF_JS, conf="high", ls="{typography.letterSpacing.normal}"):
        return tok({"fontFamily": family, "fontSize": sz, "fontWeight": wt, "lineHeight": lh,
                    "letterSpacing": ls}, "typography", desc, src, conf)

    styles = {
        "display-hero": tstyle("{typography.fontFamily.display}", "{typography.fontSize.6xl}",
                               "{typography.fontWeight.medium}", "{typography.lineHeight.display}",
                               "Dashboard hero h1: text-4xl -> sm:text-5xl -> lg:text-6xl, leading 0.98."),
        "page-title": tstyle("{typography.fontFamily.display}", "{typography.fontSize.4xl}",
                             "{typography.fontWeight.medium}", "{typography.lineHeight.4xl}",
                             "Sign-in panel h1 'FaithTech Create Pathfinder' (36/40, measured).", PF_AUTH, "medium"),
        "section-title": tstyle("{typography.fontFamily.display}", "{typography.fontSize.2xl}",
                                "{typography.fontWeight.medium}", "{typography.lineHeight.2xl}",
                                "h2 'Welcome back', card titles (24/32, measured).", PF_AUTH, "medium"),
        "subsection-title": tstyle("{typography.fontFamily.display}", "{typography.fontSize.lg}",
                                   "{typography.fontWeight.medium}", "{typography.lineHeight.lg}",
                                   "h3 'What is Create?' (18/28, measured).", PF_AUTH, "medium"),
        "body": tstyle("{typography.fontFamily.body}", "{typography.fontSize.base}",
                       "{typography.fontWeight.regular}", "{typography.lineHeight.base}",
                       "Body text 16/24 (measured on <body>).", PF_AUTH, "medium"),
        "body-sm": tstyle("{typography.fontFamily.body}", "{typography.fontSize.sm}",
                          "{typography.fontWeight.regular}", "{typography.lineHeight.sm}",
                          "Secondary text, inputs on md+ (14/20)."),
        "label": tstyle("{typography.fontFamily.body}", "{typography.fontSize.sm}",
                        "{typography.fontWeight.medium}", "{typography.lineHeight.sm}",
                        "Form labels and button text (14/20 medium, measured).", PF_AUTH, "medium"),
        "eyebrow": tstyle("{typography.fontFamily.body}", "{typography.fontSize.xs}",
                          "{typography.fontWeight.bold}", "{typography.lineHeight.xs}",
                          "Eyebrow above titles. Pathfinder: `text-xs font-bold capitalize text-primary`; "
                          "PathCreators uses `text-link` (light primary fails AA as text, A2)."),
    }

    # The PathCreators type scale (X-10 WP-0; audit 01 §3). Each role is a complete style; the
    # frontend gets `text-<role>` (size, leading, tracking, weight) and `type-<role>` (+ family).
    def role(family, sz, lh, wt, desc, ls="0em"):
        return tok({"fontFamily": "{typography.fontFamily." + family + "}", "fontSize": sz,
                    "fontWeight": "{typography.fontWeight." + wt + "}", "lineHeight": lh, "letterSpacing": ls},
                   "typography", desc, OURS, "low")

    scale = {
        "display": role("display", "2.5rem", "2.75rem", "medium", "Auth brand panel, empty hero (40/44).",
                        "-0.02em"),
        "h1": role("display", "1.875rem", "2.25rem", "medium", "Page title, owned by PageHeader (30/36).",
                   "-0.015em"),
        "h1-compact": role("display", "1.5rem", "1.875rem", "medium", "Page title below the sm breakpoint "
                                                                       "(24/30); `type-h1` switches to it.",
                           "-0.01em"),
        "h2": role("display", "1.25rem", "1.75rem", "medium", "Section heading (20/28)."),
        "h3": role("body", "1rem", "1.5rem", "semibold", "Card, panel and dialog title (16/24 Inter 600)."),
        "h4": role("body", "0.875rem", "1.25rem", "semibold", "Group label inside a card (14/20 Inter 600)."),
        "body": role("body", "0.9375rem", "1.5rem", "regular", "App body text (15/24). Inputs stay 16px on "
                                                               "phones so iOS does not zoom."),
        "small": role("body", "0.875rem", "1.25rem", "regular", "Secondary text, table cells (14/20)."),
        "label": role("body", "0.875rem", "1.25rem", "medium", "Labels, buttons, nav (14/20 Inter 500)."),
        "caption": role("body", "0.75rem", "1rem", "medium", "Captions, badges, meta (12/16 Inter 500)."),
        "mono": role("mono", "0.8125rem", "1.25rem", "regular", "Codes, commands, IDs (13/20)."),
    }

    space = {k: tok(v, "dimension", d, OURS, "low") for k, v, d in (
        ("inline", "0.5rem", "Icon to label, chips in a row (8px)."),
        ("stack", "0.75rem", "Items in a list or a card body (12px)."),
        ("field", "1rem", "Between form fields (16px)."),
        ("card-dense", "1.25rem", "Card padding, dense (20px)."),
        ("card", "1.5rem", "Card padding (24px); PageHeader to content (24px)."),
        ("section", "2.5rem", "Between page sections (40px)."),
    )}

    def shadow_layers(*layers):
        return [{"color": "{color.shadow-color}", "offsetX": "0px", "offsetY": y, "blur": b, "spread": s}
                for y, b, s in layers]

    elevation = {
        "e0": tok("none", "shadow", "Flat: a 1px `border` on `card`/`surface`, no shadow (cards, tables).",
                  OURS, "low"),
        "e1": tok(shadow_layers(("1px", "2px", "0px"), ("4px", "12px", "-2px")), "shadow",
                  "Menus, popovers, toasts: `surface-raised` + `border-strong` + this shadow. The colour is "
                  "the theme's `shadow-color`.", OURS, "low"),
        "e2": tok(shadow_layers(("2px", "4px", "0px"), ("12px", "32px", "-8px")), "shadow",
                  "Dialogs and sheets, over the `scrim`.", OURS, "low"),
        "e3": tok(shadow_layers(("4px", "8px", "0px"), ("24px", "56px", "-12px")), "shadow",
                  "Command palette and anything above a dialog.", OURS, "low"),
    }

    rem = lambda n: f"{n * 0.25:g}rem"  # noqa: E731
    spacing = {str(n).replace(".", "_"): tok(rem(n), "dimension", f"Tailwind spacing {n} ({n * 4:g}px).",
                                              PF_CSS, "high")
               for n in (0, 0.5, 1, 1.5, 2, 3, 4, 5, 6, 7, 8, 10, 12, 16)}

    radius = {
        "base": tok("8px", "dimension", "`--radius: 8px` (rounded-lg): buttons, cards, selects.", PF_CSS, "high"),
        "md": tok("6px", "dimension", "calc(var(--radius) - 2px): inputs, sm/lg buttons.", PF_CSS, "high"),
        "sm": tok("4px", "dimension", "calc(var(--radius) - 4px).", PF_CSS, "high"),
        "none": tok("0px", "dimension", "Progress bars and stat grids are square (`rounded-none`).", PF_JS, "high"),
        "full": tok("9999px", "dimension", "Badges/pills.", PF_CSS, "high"),
    }
    shadow = {
        "none": tok("none", "shadow", "Default for accent/feature cards (`shadow-none`); Pathfinder separates "
                    "with borders and colour blocks rather than elevation.", PF_JS, "high"),
        "sm": tok({"color": "#0000000D", "offsetX": "0px", "offsetY": "1px", "blur": "2px", "spread": "0px"},
                  "shadow", "Card (shadcn `shadow-sm`).", PF_CSS, "high"),
        "md": tok({"color": "#0000001A", "offsetX": "0px", "offsetY": "4px", "blur": "6px", "spread": "-1px"},
                  "shadow", "Popover/menu (Tailwind `shadow-md`, first layer).", PF_CSS, "high"),
        "lg": tok({"color": "#0000001A", "offsetX": "0px", "offsetY": "10px", "blur": "15px", "spread": "-3px"},
                  "shadow", "Dialog/toast (Tailwind `shadow-lg`, first layer).", PF_CSS, "high"),
    }
    focus = {
        "ringWidth": tok("2px", "dimension", "`focus-visible:ring-2` in --ring colour.", PF_CSS, "high"),
        "ringOffset": tok("2px", "dimension", "`ring-offset-2` in --background colour.", PF_CSS, "high"),
    }
    breakpoint = {k: tok(v, "dimension", f"Tailwind `{k}:` min-width.", PF_CSS, "high")
                  for k, v in (("sm", "640px"), ("md", "768px"), ("lg", "1024px"), ("2xl", "1400px"))}
    layout = {
        "container-max": tok("1400px", "dimension", "shadcn container max-width.", PF_CSS, "high"),
        "container-padding": tok("2rem", "dimension", "shadcn container side padding.", PF_CSS, "high"),
        "grid-dot-size": tok("48px", "dimension", "`.technical-grid` dot pitch (2px dots).", PF_CSS, "high"),
        "control-height": tok("2.5rem", "dimension", "Button/input h-10 (Pathfinder auth uses h-11 = 44px).",
                              PF_JS, "high"),
        "control-height-touch": tok("2.75rem", "dimension", "Inputs, selects and lg buttons on phones (44px "
                                    "touch target).", OURS, "low"),
        "container-content": tok("64rem", "dimension", "Readable column for forms and settings (`max-w-content`).",
                                 OURS, "low"),
        "container-narrow": tok("36rem", "dimension", "Focused task flows: sign-in, intake, device "
                                "(`max-w-narrow`).", OURS, "low"),
    }
    motion = {
        "duration-fast": tok("150ms", "duration", "Radix enter/exit animations (`animate-in`).", PF_CSS, "high"),
        "duration-base": tok("200ms", "duration", "Sheets and toasts sliding in.", OURS, "low"),
        "ease-standard": tok("cubic-bezier(0.2, 0, 0, 1)", "cubicBezier", "Enter/exit easing.", OURS, "low"),
        "hover-lift": tok("-0.25rem", "dimension", "Cards lift on hover (`hover:-translate-y-1`).", PF_CSS, "high"),
    }

    return {
        "$description": ("PathCreators design tokens derived from Pathfinder (pathfinder.faithtech.com) and "
                         "faithtech.com, captured " + CAPTURED + ". W3C Design Tokens (DTCG) style. "
                         "`source.*` = captured facts; `color.dark|light` = semantic theme for PathCreators "
                         "(shadcn/ui variable names, dark is the default as in Pathfinder; tokens.css is the "
                         "same theme as CSS variables). STATUS: awaiting FaithTech confirmation (E03.S1.T2, "
                         "docs/brand/review-request.md)."),
        "$extensions": {"org.pathcreators.brand": {
            "captured": CAPTURED, "status": "awaiting-faithtech-confirmation",
            "confidence": {"high": "read from CSS/asset", "medium": "measured from computed style/screenshot",
                           "low": "inferred or proposed by PathCreators"},
            "generator": "docs/brand/tools/build_tokens.py"}},
        "source": src,
        "color": {"dark": dark, "light": light},
        "typography": {"fontFamily": font, "fontWeight": weight, "fontSize": size, "lineHeight": leading,
                       "letterSpacing": tracking, "style": styles, "scale": scale},
        "spacing": spacing,
        "space": space,
        "radius": radius,
        "shadow": shadow,
        "elevation": elevation,
        "focus": focus,
        "breakpoint": breakpoint,
        "layout": layout,
        "motion": motion,
    }


def resolve(tokens: dict, value):
    while isinstance(value, str) and value.startswith("{"):
        node = tokens
        for part in value.strip("{}").split("."):
            node = node[part]
        value = node["$value"]
    return value


# --- tokens.css (shadcn/ui variables) ---------------------------------------------------
def build_css(tokens: dict) -> str:
    def block(selector: str, theme: str, scheme: str) -> list[str]:
        lines = [f"{selector} {{", f"  color-scheme: {scheme};"]
        for name, t in tokens["color"][theme].items():
            hex_ = resolve(tokens, t["$value"])
            lines.append(f"  --{name}: {hsl_triplet(hex_)}; /* {hex_} */")
        return lines + ["}"]

    def fam(key: str) -> str:
        return ", ".join(f"'{f}'" if " " in f else f for f in resolve(tokens, tokens["typography"]["fontFamily"][key]["$value"]))

    head = [
        "/* GENERATED by docs/brand/tools/build_tokens.py from tokens.json. Do not edit by hand. */",
        "/*",
        " * shadcn/ui theme for PathCreators (Pathfinder brand). Every colour is an `H S% L%` triplet,",
        " * or `H S% L% / A` when the token has alpha, so use it as hsl(var(--name)).",
        " *",
        " * Theme convention: DARK IS THE DEFAULT, as in Pathfinder.",
        " *   :root, .dark  -> dark theme (applies with no class, e.g. before JS runs)",
        " *   .light        -> light theme (the toggle)",
        " * Tailwind: darkMode: ['class'] (the `dark:` variant needs the .dark class on <html>).",
        " * next-themes: attribute='class', defaultTheme='dark', themes={['dark','light']}, enableSystem={false}.",
        " *",
        " * Tokens with alpha (border, sidebar-border, grid-dot) already carry it: map them as",
        " * hsl(var(--x)) and never add a Tailwind opacity modifier (bg-border/50) to them.",
        " */",
        "",
    ]
    common = [":root {",
              f"  --radius: {tokens['radius']['base']['$value']};",
              f"  --font-display: {fam('display')};",
              f"  --font-body: {fam('body')};",
              f"  --font-mono: {fam('mono')};",
              "}", ""]
    return "\n".join(head + common + block(":root,\n.dark", "dark", "dark") + [""]
                     + block(".light", "light", "light")) + "\n"


def css_roundtrip_errors(tokens: dict) -> list[str]:
    """Every triplet must paint the token's colour to within 1/255 per channel."""
    errs = []
    for theme in ("dark", "light"):
        for name, t in tokens["color"][theme].items():
            hex_ = resolve(tokens, t["$value"])
            back = triplet_hex(hsl_triplet(hex_))
            if any(abs(a - b) > 1 / 255 + 1e-9 for a, b in zip(rgba(hex_)[:3], rgba(back)[:3])):
                errs.append(f"{theme}:{name} {hex_} -> {hsl_triplet(hex_)} -> {back}")
    return errs


# --- WCAG contrast check -----------------------------------------------------------
# (foreground, background, minimum) per theme: 4.5 text, 3.0 non-text UI (1.4.11).
# "token/NN" applies a Tailwind opacity modifier (hover states such as hover:bg-accent/90).
PAIRS = [
    # text on surfaces
    ("foreground", "background", 4.5), ("foreground", "card", 4.5), ("foreground", "muted", 4.5),
    ("card-foreground", "card", 4.5), ("popover-foreground", "popover", 4.5),
    ("muted-foreground", "background", 4.5), ("muted-foreground", "card", 4.5),
    ("muted-foreground", "muted", 4.5), ("muted-foreground", "secondary", 4.5),
    ("link", "background", 4.5), ("link", "card", 4.5), ("link", "muted", 4.5), ("link", "secondary", 4.5),
    # text on fills (buttons, badges, alerts) and their hover states
    ("accent-foreground", "accent", 4.5), ("accent-foreground", "accent/90", 4.5),
    ("primary-foreground", "primary", 4.5), ("primary-foreground", "primary/80", 4.5),
    ("secondary-foreground", "secondary", 4.5), ("secondary-foreground", "secondary/80", 4.5),
    ("destructive-foreground", "destructive", 4.5), ("destructive-foreground", "destructive/90", 4.5),
    ("success-foreground", "success", 4.5), ("warning-foreground", "warning", 4.5),
    ("info-foreground", "info", 4.5),
    # status colours used as text
    ("destructive", "background", 4.5), ("destructive", "card", 4.5),
    ("success", "background", 4.5), ("success", "card", 4.5), ("success", "muted", 4.5),
    ("info", "background", 4.5), ("info", "card", 4.5), ("info", "muted", 4.5),
    # sidebar
    ("sidebar-foreground", "sidebar-background", 4.5), ("sidebar-foreground", "sidebar-accent", 4.5),
    ("sidebar-accent-foreground", "sidebar-accent", 4.5),
    ("sidebar-primary-foreground", "sidebar-primary", 4.5),
    ("sidebar-ring", "sidebar-background", 3.0), ("sidebar-ring", "sidebar-accent", 3.0),
    # non-text UI (1.4.11): field edges, focus ring, chart marks
    ("input", "background", 3.0), ("input", "card", 3.0), ("input", "muted", 3.0), ("input", "secondary", 3.0),
    ("ring", "background", 3.0), ("ring", "card", 3.0), ("ring", "muted", 3.0), ("ring", "secondary", 3.0),
    *[(f"chart-{i}", bg, 3.0) for i in range(1, 6) for bg in ("background", "card")],
    # X-10 WP-0 neutral roles: text on every surface and on the neutral hover/subtle fills
    *[(fg, bg, 4.5) for fg in ("foreground", "muted-foreground")
      for bg in ("surface", "surface-raised", "hover", "subtle")],
    ("foreground", "hover", 4.5, "card"), ("foreground", "hover", 4.5, "surface-raised"),
    ("muted-foreground", "hover", 4.5, "surface-raised"),
    ("popover-foreground", "surface-raised", 4.5), ("link", "surface", 4.5), ("link", "surface-raised", 4.5),
    ("destructive", "surface-raised", 4.5),
    ("input", "surface", 3.0), ("input", "surface-raised", 3.0),
    ("ring", "surface", 3.0), ("ring", "surface-raised", 3.0), ("ring", "hover", 3.0),
    # X-10 WP-0 status roles: subtle text/icon on its subtle fill, over the page, a card and a dialog
    *[(f"{s}-subtle-foreground", f"{s}-subtle", 4.5, page)
      for s in ("success", "warning", "info", "destructive") for page in ("background", "card", "surface-raised")],
    *[(f"{s}-subtle-foreground", bg, 4.5) for s in ("success", "warning", "info", "destructive")
      for bg in ("background", "card")],
    # Progress bar tones against their track (1.4.11)
    *[(tone, "secondary", 3.0) for tone in ("primary", "success", "info", "destructive")],
    # alert title and description text on the subtle fills
    *[(fg, f"{s}-subtle", 4.5, page) for fg in ("foreground", "muted-foreground")
      for s in ("success", "warning", "info", "destructive") for page in ("background", "card")],
]
# Measured and reported, but expected to fail: the guide forbids these uses.
FORBIDDEN = [
    ("light", "warning", "background", 4.5, "`warning` as text (use a warning fill + warning-foreground)"),
    ("light", "warning", "background", 3.0, "`warning` as a standalone icon on light"),
    ("dark", "warning", "background", 4.5, "`warning` as text (allowed by contrast in dark, forbidden for consistency)"),
]


def colour(tokens: dict, theme: str, spec: str) -> str:
    name, _, alpha = spec.partition("/")
    hex_ = resolve(tokens, tokens["color"][theme][name]["$value"])
    return with_alpha(hex_, int(alpha) / 100) if alpha else hex_


def measure(tokens: dict, theme: str, fg: str, bg: str, page: str = "background") -> tuple[str, str, float]:
    """`bg` may be translucent: it is painted over `page` (a theme surface, the page by default)."""
    a, b = colour(tokens, theme, fg), colour(tokens, theme, bg)
    under = colour(tokens, theme, page)
    if rgba(under)[3] < 1:
        under = over(under, colour(tokens, theme, "background"))
    return a, b, contrast(a, b, under)


def check(tokens: dict, verbose: bool = True) -> list[str]:
    failures = []
    for theme in ("dark", "light"):
        for fg, bg, minimum, *page in PAIRS:
            a, b, r = measure(tokens, theme, fg, bg, *page)
            ok = r >= minimum
            where = bg + (f" over {page[0]}" if page else "")
            if verbose:
                print(f"{'PASS' if ok else 'FAIL'}  {theme:5} {fg:26} {a:9} on {where:22} {b:9}  {r:5.2f}:1 (>= {minimum})")
            if not ok:
                failures.append(f"{theme}:{fg}/{where}")
    for theme, fg, bg, minimum, why in FORBIDDEN:
        a, b, r = measure(tokens, theme, fg, bg)
        if verbose:
            print(f"INFO  {theme:5} {fg:26} {a:9} on {bg:22} {b:9}  {r:5.2f}:1  forbidden: {why}")
    return failures


# --- generated blocks in the guide ------------------------------------------------------
def guide_blocks(tokens: dict) -> dict[str, str]:
    def t(theme, name):
        return colour(tokens, theme, name)

    def on(theme, fg, bg):
        return cr(t(theme, fg), t(theme, bg), t(theme, "background"))

    # A1-A11: findings in Pathfinder and our token for each (ratios computed here).
    rows = [
        ("A1", f"Light theme link text `#C75000` at 12–14px on `#FAFAFA`", cr("#C75000", "#FAFAFA"),
         "1.4.3 needs 4.5:1",
         f"`color.light.link` = **`{t('light', 'link')}`**, ink with an underline ({on('light', 'link', 'background')}; "
         f"{on('light', 'link', 'muted')} on muted; {on('light', 'link', 'secondary')} on secondary). "
         f"First adjusted to `{LIGHT_LINK}`; X-10 replaced the brown with ink for brand parity. "
         "Links, the `link` button variant and eyebrows use `text-link`."),
        ("A2", "Light `--primary` `#EB6600` used as text (Pathfinder's link button, eyebrows)",
         cr("#EB6600", "#FAFAFA"), "1.4.3",
         f"Light `primary` is now ink **`{t('light', 'primary')}`** (X-10 brand parity), with white text "
         f"{on('light', 'primary-foreground', 'primary')}; orange is no longer used. Text uses `link` (A1); "
         "the ring uses `ring` (A10)."),
        ("A3", "Dark form-field border, white @ 15% on black",
         cr("#FFFFFF26", "#000000", "#000000"), "1.4.11 needs 3:1",
         f"`color.dark.input` = **`{DARK_INPUT}`** ({on('dark', 'input', 'background')}; "
         f"{on('dark', 'input', 'card')} on card; {on('dark', 'input', 'muted')} on muted). Decorative `border` unchanged."),
        ("A4", "Light form-field border, black @ 28% on `#FAFAFA`",
         cr("#00000047", "#FAFAFA", "#FAFAFA"), "1.4.11",
         f"`color.light.input` = **`{LIGHT_INPUT}`** ({on('light', 'input', 'background')}; "
         f"{on('light', 'input', 'muted')} on muted; {on('light', 'input', 'secondary')} on secondary)"),
        ("A5", "Dark destructive button: white on `#EF4343`", cr("#FFFFFF", "#EF4343"), "1.4.3",
         f"`color.dark.destructive-foreground` = **`#000000`** ({on('dark', 'destructive-foreground', 'destructive')}; "
         f"{on('dark', 'destructive-foreground', 'destructive/90')} on hover `destructive/90`)"),
        ("A6", "Black logo (ink `#16160C`) on black background (phone sign-in)", cr("#16160C", "#000000"),
         "1.1.1 / 1.4.11", "Use a white or knockout logo on dark (lockup sketches render in `currentColor`)"),
        ("A7", "\"Forgot password?\" text button shows **no focus indicator** when tabbed to (box-shadow none)",
         "n/a", "2.4.7", "Every interactive element gets the 2px ring, including text links"),
        ("A8", "Yellow `#FFD900` button on light `#FAFAFA` has a weak edge. The label carries meaning, so this "
               "passes, but don't rely on yellow alone to show that something is a button.",
         cr("#FFD900", "#FAFAFA"), "n/a", "Keep a text label on every button"),
        ("A9", "We could not check whether the \"What is Create?\" Google Drive embed has captions", "n/a",
         "1.2.2", "PathCreators videos ship with captions. Pathfinder's own walkthrough videos already have "
                  "`.vtt` files (`PF-JS`)."),
        ("A10", "Light focus ring `#EB6600` on muted / secondary surfaces",
         f"{cr('#EB6600', PL['muted'])} / {cr('#EB6600', PL['secondary'])}", "1.4.11",
         f"`color.light.ring` = **`{LIGHT_RING}`** (Pathfinder's own `--primary-text`): "
         f"{on('light', 'ring', 'background')} / {on('light', 'ring', 'muted')} / {on('light', 'ring', 'secondary')} "
         "on background / muted / secondary"),
        ("A11", "Proposed light `warning` `#FFB300` used as text or as a bare icon", cr("#FFB300", "#FAFAFA"),
         "1.4.3 / 1.4.11",
         "**Forbidden as text in both themes** (and as a bare icon on light). Warnings use a `bg-warning "
         f"text-warning-foreground` fill ({on('light', 'warning-foreground', 'warning')} light, "
         f"{on('dark', 'warning-foreground', 'warning')} dark), or an icon next to `foreground` text."),
    ]
    table = ["| # | Finding in Pathfinder (or in our proposal) | Ratio | WCAG | PathCreators token |",
             "| --- | --- | --- | --- | --- |"]
    table += [f"| {a} | {b} | {r} | {w} | {tk} |" for a, b, r, w, tk in rows]
    n = len(PAIRS) * 2
    table += ["", f"`python3 docs/brand/tools/build_tokens.py --check` runs all {n} theme contrast pairs "
              f"({len(PAIRS)} per theme: text 4.5:1, UI 3:1, hover states with their opacity modifier). They all "
              "pass with the adjusted tokens. It also lists the forbidden uses above with their (failing) ratios, "
              "and fails if `tokens.json`, `tokens.css` or this table are out of date."]

    status = ["| Role | Dark | Light |", "| --- | --- | --- |"]

    def cell(theme, name, note=""):
        fg = f"{name}-foreground"
        return (f"`{t(theme, name)}` {note}; as text {on(theme, name, 'background')} on background · "
                f"fill with `{t(theme, fg)}` text {on(theme, fg, name)}")

    status.append(f"| success | {cell('dark', 'success', '(green-200)')} | {cell('light', 'success', '(darkened green-200)')} |")
    status.append(f"| warning | `{t('dark', 'warning')}` (orange-100). **Fill only**, with `{t('dark', 'warning-foreground')}` "
                  f"text {on('dark', 'warning-foreground', 'warning')}; never `text-warning` | "
                  f"`{t('light', 'warning')}` **fill only**, with `{t('light', 'warning-foreground')}` text "
                  f"{on('light', 'warning-foreground', 'warning')}. As text it would be {on('light', 'warning', 'background')} (A11) |")
    status.append(f"| info | {cell('dark', 'info', '(blue-100)')} | {cell('light', 'info', '(darkened blue-200)')} |")
    status.append(f"| error | `{t('dark', 'destructive')}` (Pathfinder); as text {on('dark', 'destructive', 'background')}; "
                  f"fill with `{t('dark', 'destructive-foreground')}` text (A5) | `{t('light', 'destructive')}` (Pathfinder); "
                  f"as text {on('light', 'destructive', 'background')}; fill with white text "
                  f"{on('light', 'destructive-foreground', 'destructive')} |")

    arcs = {k: a for k, (a, _, _) in cycle.items()}
    tiles = {k: tl for k, (_, tl, _) in cycle.items()}
    fills = list(arcs.values()) + list(tiles.values())
    on_black_text = [contrast("#000000", f) for f in fills]
    phase = (f"Use these **only to mark the phases** (step indicators, tags, small fills with black text). "
             f"Never use them as text on light backgrounds: **all four arc colours fail 4.5:1** on `#FAFAFA` ("
             + ", ".join(f"{k.title()} {cr(v, '#FAFAFA')}" for k, v in arcs.items())
             + "). On black they read better, but use them as marks there too, not as body text. Black text on any "
             f"arc or tile colour passes: {min(on_black_text):.1f}:1 to {max(on_black_text):.1f}:1.")

    # X-10 WP-0: neutral roles and subtle status roles, with what each is measured against.
    roles = ["| Role | Dark | Light | Use |", "| --- | --- | --- | --- |"]
    for name, (_, _, note) in NEUTRALS.items():
        def show(theme, name=name):
            value = t(theme, name)
            if name in ("scrim", "shadow-color", "border-strong"):
                return f"`{value}`"
            return (f"`{value}`; foreground {on(theme, 'foreground', name)}, "
                    f"muted {on(theme, 'muted-foreground', name)}")
        roles.append(f"| `{name}` | {show('dark')} | {show('light')} | {note} |")
    for st in STATUS:
        def show_status(theme, st=st):
            return (f"bg `{t(theme, st + '-subtle')}` · text `{t(theme, st + '-subtle-foreground')}` "
                    f"{on(theme, st + '-subtle-foreground', st + '-subtle')} · border `{t(theme, st + '-border')}`")
        roles.append(f"| `{st}-subtle` | {show_status('dark')} | {show_status('light')} | "
                     f"Tinted alert, subtle badge, status dot. |")

    scale_rows = ["| Role | Size / line height | Tracking | Face, weight | Utility |",
                  "| --- | --- | --- | --- | --- |"]
    px = lambda v: f"{float(v.removesuffix('rem')) * 16:g}"  # noqa: E731
    for name, token in tokens["typography"]["scale"].items():
        v = token["$value"]
        face = v["fontFamily"].strip("{}").rsplit(".", 1)[1]
        weight = resolve(tokens, v["fontWeight"])
        util = f"`type-{name}`" if not name.endswith("-compact") else "(`type-h1` below `sm`)"
        scale_rows.append(f"| {name} | {px(v['fontSize'])}/{px(v['lineHeight'])} | {v['letterSpacing']} | "
                          f"{face} {weight} | {util} |")

    elevation_rows = ["| Level | Shadow | Use |", "| --- | --- | --- |"]
    for name, token in tokens["elevation"].items():
        v = token["$value"]
        shadow_css = "none" if v == "none" else ", ".join(
            f"{x['offsetX']} {x['offsetY']} {x['blur']} {x['spread']}" for x in v)
        elevation_rows.append(f"| `shadow-{name}` | {shadow_css} | {token['$description']} |")

    return {"accessibility-table": "\n".join(table), "status-colours": "\n".join(status),
            "phase-contrast": phase, "foundation-roles": "\n".join(roles),
            "type-scale": "\n".join(scale_rows), "elevation": "\n".join(elevation_rows)}


def apply_blocks(text: str, blocks: dict[str, str]) -> str:
    for name, body in blocks.items():
        pat = re.compile(rf"(<!-- generated:{name}:start[^>]*-->\n)(.*?)(\n<!-- generated:{name}:end -->)", re.S)
        if not pat.search(text):
            raise SystemExit(f"guide is missing the generated block markers for {name!r}")
        text = pat.sub(lambda m: m.group(1) + body + m.group(3), text)
    return text


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(BRAND / "tokens.json"), help="tokens.json path (tokens.css goes next to it)")
    ap.add_argument("--check", action="store_true",
                    help="write nothing; exit 1 if an output is stale, a CSS triplet drifts, or any AA pair fails")
    ap.add_argument("-q", "--quiet", action="store_true", help="print failures only")
    args = ap.parse_args()

    out_json = Path(args.out)
    out_css = out_json.with_suffix(".css")
    tokens = build()
    outputs = {
        out_json: json.dumps(tokens, indent=2, ensure_ascii=False) + "\n",
        out_css: build_css(tokens),
        GUIDE: apply_blocks(GUIDE.read_text(), guide_blocks(tokens)),
    }

    failures = check(tokens, verbose=not args.quiet)
    failures += [f"css-roundtrip {e}" for e in css_roundtrip_errors(tokens)]
    if args.check:
        for path, text in outputs.items():
            if not path.exists() or path.read_text() != text:
                failures.append(f"stale {path.relative_to(BRAND) if path.is_relative_to(BRAND) else path} "
                                "(run build_tokens.py without --check)")
    else:
        for path, text in outputs.items():
            if not path.exists() or path.read_text() != text:
                path.write_text(text)
                print(f"wrote {path}", file=sys.stderr)
    if failures:
        print("FAILED: " + "; ".join(failures), file=sys.stderr)
        sys.exit(1)
    print(f"OK: {len(PAIRS) * 2} contrast pairs pass; tokens.json, tokens.css and the guide tables are current.",
          file=sys.stderr)


if __name__ == "__main__":
    main()
