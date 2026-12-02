#!/usr/bin/env python3
"""Build the PathCreators user guide (docs/guide/*.md) into a static site in docs/guide/_site/.

Standard library only: a small Markdown converter for the subset the guide uses (headings,
paragraphs, nested lists, fenced code, tables, block quotes, images, links, bold, italic, code).

    python3 docs/guide/tools/build_site.py            # or: just guide
    python3 docs/guide/tools/build_site.py --out DIR

The web app serves it at /guide/ (frontend/scripts/guide-plugin.ts builds it into
frontend/public/guide/; the web image builds it in its own stage, frontend/Dockerfile).
The site works under any path, on any static host or straight from disk (file://): search reads
its index from a JS file, and every link is relative, except "Back to PathCreators" (--app-url).
Images with a `<name>.thumb.png` next to them show the small copy in the page, and the full
size in the screenshot viewer. Links to .md pages become .html; links that leave
the guide (for example to docs/runbook/) become plain text, because only the guide is published.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

GUIDE = Path(__file__).resolve().parent.parent
ASSETS = Path(__file__).resolve().parent / "site"

# --- Navigation --------------------------------------------------------------------------------

ROLES = [
    ("builder", "Builder"),
    ("team-member", "Team member"),
    ("team-leader", "Team leader"),
    ("organiser", "Organiser"),
    ("admin", "Admin"),
]
SECTION_ORDER = {
    "getting-started": [
        "open-an-invite-link",
        "sign-in",
        "find-your-way-around",
        "your-account",
    ],
    "reference": [
        "screens",
        "statuses-and-badges",
        "roles-and-permissions",
        "limits-and-timings",
    ],
    "explanation": [
        "how-a-build-night-works",
        "ai-budget-and-access-window",
        "invite-links-and-accounts",
        "getting-help",
    ],
}
EXCLUDE: set[str] = set()  # pages built but left out of the sidebar: see nav()


@dataclass
class Page:
    src: Path  # absolute .md path
    rel: str  # posix path relative to the guide, e.g. how-to/builder/deploy-your-app.md
    out: str  # posix output path, e.g. how-to/builder/deploy-your-app.html
    title: str = ""
    nav_title: str = ""
    section: str = ""  # breadcrumb / search label
    kind: str = ""  # tutorial, how-to, reference, explanation, getting-started, home, glossary
    html: str = ""
    toc: list[tuple[int, str, str]] = field(default_factory=list)
    text: str = ""
    headings: list[tuple[str, str]] = field(default_factory=list)


def out_path(rel: str) -> str:
    if rel == "README.md":
        return "index.html"
    return rel[: -len(".md")] + ".html"


def nav_label(title: str) -> str:
    t = re.sub(r"^How to ", "", title)
    return t[:1].upper() + t[1:]


# --- Markdown: inline --------------------------------------------------------------------------

RAW_IMG = re.compile(r"<img\s[^>]*>")
CODE_SPAN = re.compile(r"(`+)(.+?)\1", re.S)
IMAGE = re.compile(r'!\[([^\]]*)\]\(([^()\s]+(?:\([^()\s]*\))?[^()\s]*)(?:\s+&quot;(.*?)&quot;)?\)')
LINK = re.compile(r'\[((?:[^\[\]]|\[[^\]]*\])*)\]\(([^()\s]+(?:\([^()\s]*\))?[^()\s]*)(?:\s+&quot;(.*?)&quot;)?\)')


class Renderer:
    def __init__(self, page: Page, site: "Site"):
        self.page = page
        self.site = site
        self.slugs: dict[str, int] = {}

    # Links and images ----------------------------------------------------------------------

    def resolve(self, url: str) -> tuple[str | None, str | None]:
        """Return (href, outside_path). href None means: render as text."""
        url = html.unescape(url)
        if re.match(r"^[a-z][a-z0-9+.-]*:", url, re.I) or url.startswith("#"):
            return url, None
        path, _, frag = url.partition("#")
        target = (self.page.src.parent / path).resolve()
        try:
            rel = target.relative_to(GUIDE).as_posix()
        except ValueError:
            try:
                outside = target.relative_to(GUIDE.parent.parent).as_posix()
            except ValueError:
                outside = path
            return None, outside
        if rel.endswith(".md"):
            if not target.exists():
                self.site.warn(f"{self.page.rel}: link to missing page {url}")
            dest = out_path(rel)
        else:
            if not target.exists():
                self.site.warn(f"{self.page.rel}: link to missing file {url}")
            dest = rel
        here = PurePosixPath(self.page.out).parent
        href = relpath(dest, here)
        return href + (("#" + frag) if frag else ""), None

    def image(self, m: re.Match) -> str:
        alt, url = m.group(1), m.group(2)
        href, outside = self.resolve(url)
        if href is None:
            self.site.warn(f"{self.page.rel}: image outside the guide {url}")
            return ""
        src_file = (self.page.src.parent / html.unescape(url)).resolve()
        size = image_size(src_file)
        dims = f' width="{size[0]}" height="{size[1]}"' if size else ""
        if not alt.strip():
            self.site.warn(f"{self.page.rel}: image without alt text {url}")
        # Phone captures (390 px wide at 2x, taller than wide) show at phone size, not full width.
        phone = bool(size and (size[0] == 780 or (size[0] <= 1000 and size[1] > size[0] * 1.05))) or "phone" in url
        cls = "zoom phone" if phone else "zoom"
        return (
            f'<a class="{cls}" href="{href}" data-zoom><img src="{href}" alt="{alt}"'
            f' loading="lazy" decoding="async"{dims}></a>'
        )

    def raw_img(self, tag: str) -> str:
        """An <img> written as HTML in the Markdown (thumbnails in tables): fix its src, lazy-load it."""
        m = re.search(r'src="([^"]+)"', tag)
        if not m:
            return html.escape(tag)
        href, _ = self.resolve(m.group(1))
        if href is None:
            return ""
        if 'alt="' not in tag:
            self.site.warn(f"{self.page.rel}: image without alt text {m.group(1)}")
        # A small copy next to the image (`<name>.thumb.png`) is shown in the page; the viewer
        # opens the full-size image.
        full = (self.page.src.parent / html.unescape(m.group(1))).resolve()
        thumb = full.with_name(f"{full.stem}.thumb{full.suffix}")
        src = href
        if thumb.exists():
            src = href[: -len(full.name)] + thumb.name
        tag = tag.replace(m.group(0), f'src="{src}"')
        if "loading=" not in tag:
            tag = tag.replace("<img ", '<img loading="lazy" decoding="async" ', 1)
        return f'<a class="zoom thumb" href="{href}" data-zoom>{tag}</a>'

    def link(self, m: re.Match) -> str:
        text, url = m.group(1), m.group(2)
        inner = emphasis(text)  # already escaped; code spans are still placeholders
        href, outside = self.resolve(url)
        if href is None:
            return f'<span class="offsite" title="In the repository: {html.escape(outside or "")}">{inner}</span>'
        ext = href.startswith(("http://", "https://"))
        attrs = ' rel="noopener" target="_blank"' if ext else ""
        cls = ' class="ext"' if ext else ""
        return f'<a href="{href}"{cls}{attrs}>{inner}</a>'

    # Inline --------------------------------------------------------------------------------

    def inline(self, text: str, nested: bool = False) -> str:
        stash: list[str] = []

        def keep(s: str) -> str:
            stash.append(s)
            return f"\x00{len(stash) - 1}\x00"

        text = CODE_SPAN.sub(lambda m: keep(f"<code>{html.escape(m.group(2).strip(), quote=False)}</code>"), text)
        text = re.sub(r"<!--.*?-->", "", text, flags=re.S)  # hidden notes, e.g. code citations
        text = RAW_IMG.sub(lambda m: keep(self.raw_img(m.group(0))), text)
        text = html.escape(text, quote=True)
        text = IMAGE.sub(lambda m: keep(self.image(m)), text)
        if not nested:
            text = LINK.sub(lambda m: keep(self.link(m)), text)
        text = emphasis(text)
        text = re.sub(r" {2,}\n", "<br>\n", text)
        text = text.replace("\\|", "|")
        while "\x00" in text:
            text = re.sub(r"\x00(\d+)\x00", lambda m: stash[int(m.group(1))], text)
        return text

    # Blocks --------------------------------------------------------------------------------

    def slug(self, text: str) -> str:
        s = re.sub(r"<[^>]+>", "", text)
        s = html.unescape(s).strip().lower()
        s = re.sub(r"[^\w\- ]", "", s, flags=re.U).replace(" ", "-")
        n = self.slugs.get(s)
        self.slugs[s] = 0 if n is None else n + 1
        return s if n is None else f"{s}-{n + 1}"

    def blocks(self, lines: list[str]) -> str:
        out: list[str] = []
        i, n = 0, len(lines)
        while i < n:
            line = lines[i]
            if not line.strip():
                i += 1
                continue
            m = FENCE.match(line)
            if m:
                indent, fence, lang = len(m.group(1)), m.group(2), m.group(3)
                body: list[str] = []
                i += 1
                while i < n and not lines[i].strip().startswith(fence):
                    body.append(strip_indent(lines[i], indent))
                    i += 1
                i += 1
                code = html.escape("\n".join(body), quote=False)
                cls = f' class="language-{lang}"' if lang else ""
                label = f'<span class="code-lang">{lang}</span>' if lang and lang not in ("text",) else ""
                out.append(f'<div class="code">{label}<pre><code{cls}>{code}</code></pre></div>')
                continue
            m = HEADING.match(line)
            if m:
                level, text = len(m.group(1)), m.group(2)
                inner = self.inline(text)
                if level == 1:
                    self.page.title = self.page.title or strip_tags(inner)
                    out.append(f'<h1 id="{self.slug(inner)}">{inner}</h1>')
                else:
                    hid = self.slug(inner)
                    plain = strip_tags(inner)
                    if level in (2, 3):
                        self.page.toc.append((level, hid, plain))
                    self.page.headings.append((plain, hid))
                    out.append(
                        f'<h{level} id="{hid}">{inner}<a class="anchor" href="#{hid}"'
                        f' aria-label="Link to this section: {html.escape(plain)}">#</a></h{level}>'
                    )
                i += 1
                continue
            if HR.match(line):
                out.append("<hr>")
                i += 1
                continue
            if re.match(r"^\s*<(!--|/?[a-zA-Z])", line):
                chunk = []
                while i < n and lines[i].strip():
                    chunk.append(lines[i])
                    i += 1
                out.append("\n".join(chunk))
                continue
            if "|" in line and i + 1 < n and TABLE_SEP.match(lines[i + 1]):
                rows = [line]
                aligns = [align_of(c) for c in split_row(lines[i + 1])]
                i += 2
                while i < n and lines[i].strip() and "|" in lines[i]:
                    rows.append(lines[i])
                    i += 1
                out.append(self.table(rows, aligns))
                continue
            if re.match(r"^\s*>", line):
                chunk = []
                while i < n and lines[i].strip():
                    chunk.append(re.sub(r"^\s*> ?", "", lines[i]))
                    i += 1
                inner = self.blocks(chunk)
                kind = "note"
                km = re.match(r"<p><strong>(Note|Tip|Warning|Important|Caution):</strong>", inner)
                if km:
                    kind = km.group(1).lower()
                out.append(f'<aside class="callout callout-{kind}">{inner}</aside>')
                continue
            m = LIST_ITEM.match(line)
            if m:
                html_list, i = self.list_block(lines, i)
                out.append(html_list)
                continue
            if line.startswith("    "):
                body = []
                while i < n and (lines[i].startswith("    ") or not lines[i].strip()):
                    body.append(lines[i][4:])
                    i += 1
                while body and not body[-1].strip():
                    body.pop()
                out.append(f'<div class="code"><pre><code>{html.escape(chr(10).join(body), quote=False)}</code></pre></div>')
                continue
            para = [line.strip()]
            i += 1
            while i < n and lines[i].strip() and not starts_block(lines[i]):
                para.append(lines[i].strip())
                i += 1
            out.append(self.paragraph("\n".join(para)))
        return "\n".join(out)

    def paragraph(self, text: str) -> str:
        inner = self.inline(text)
        stripped = inner.strip()
        if re.fullmatch(r'<a class="zoom[^"]*"[^>]*><img [^>]*></a>', stripped):
            return f'<figure class="shot">{stripped}</figure>'
        if stripped.startswith("<strong>Result:</strong>"):
            return f'<div class="callout callout-result"><p>{inner}</p></div>'
        if stripped.startswith("<strong>Who can do this:</strong>"):
            return f'<p class="who">{inner}</p>'
        return f"<p>{inner}</p>"

    def list_block(self, lines: list[str], i: int) -> tuple[str, int]:
        first = LIST_ITEM.match(lines[i])
        assert first
        base = len(first.group(1))
        ordered = first.group(2)[0].isdigit()
        start = int(re.match(r"\d+", first.group(2)).group(0)) if ordered else 1
        items: list[list[str]] = []
        loose = False
        n = len(lines)
        while i < n:
            m = LIST_ITEM.match(lines[i])
            if not m or abs(len(m.group(1)) - base) > 1 or m.group(2)[0].isdigit() != ordered:
                break
            spaces = len(m.group(3))
            content = len(m.group(1)) + len(m.group(2)) + (spaces if spaces <= 4 else 1)
            item = [m.group(4)]
            i += 1
            while i < n:
                ln = lines[i]
                if not ln.strip():
                    item.append("")
                    i += 1
                    continue
                ind = len(ln) - len(ln.lstrip(" "))
                if ind >= content:
                    item.append(ln[content:])
                    i += 1
                    continue
                if item[-1].strip() and not LIST_ITEM.match(ln) and not starts_block(ln):
                    item.append(ln.strip())
                    i += 1
                    continue
                break
            while item and not item[-1].strip():
                item.pop()
                if i < n and LIST_ITEM.match(lines[i]):
                    loose = True
            items.append(item)
        rendered = []
        for item in items:
            body = self.blocks(item)
            if not loose and body.startswith("<p>"):
                body = re.sub(r"^<p>(.*?)</p>", r"\1", body, count=1, flags=re.S)
            rendered.append(f"<li>{body}</li>")
        tag = "ol" if ordered else "ul"
        attrs = f' start="{start}" style="--start:{start - 1}"' if ordered and start != 1 else ""
        cls = ' class="steps"' if ordered else ""
        return f"<{tag}{cls}{attrs}>\n" + "\n".join(rendered) + f"\n</{tag}>", i

    def table(self, rows: list[str], aligns: list[str]) -> str:
        head = split_row(rows[0])
        out = ['<div class="table-wrap" tabindex="0" role="region" aria-label="Table"><table>', "<thead><tr>"]
        for k, c in enumerate(head):
            a = aligns[k] if k < len(aligns) else ""
            out.append(f'<th scope="col"{a}>{self.inline(c)}</th>')
        out.append("</tr></thead><tbody>")
        for r in rows[1:]:
            cells = split_row(r)
            out.append("<tr>")
            for k, c in enumerate(cells):
                a = aligns[k] if k < len(aligns) else ""
                out.append(f"<td{a}>{self.inline(c)}</td>")
            out.append("</tr>")
        out.append("</tbody></table></div>")
        return "".join(out)


def emphasis(text: str) -> str:
    text = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"__(?=\S)(.+?)(?<=\S)__", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*(?=\S)(.+?)(?<=\S)\*(?![\w*])", r"<em>\1</em>", text)
    return re.sub(r"(?<![\w_])_(?=\S)(.+?)(?<=\S)_(?![\w_])", r"<em>\1</em>", text)


FENCE = re.compile(r"^(\s*)(```+|~~~+)\s*([\w+-]*)\s*$")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
HR = re.compile(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$")
TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
LIST_ITEM = re.compile(r"^(\s*)([-*+]|\d{1,3}[.)])(\s+)(.*)$")


def starts_block(line: str) -> bool:
    return bool(
        FENCE.match(line)
        or HEADING.match(line)
        or re.match(r"^\s*>", line)
        or re.match(r"^\s*([-*+]|\d{1,3}[.)])\s+", line)
        or HR.match(line)
    )


def strip_indent(line: str, n: int) -> str:
    k = 0
    while k < n and k < len(line) and line[k] == " ":
        k += 1
    return line[k:]


def split_row(row: str) -> list[str]:
    row = row.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|") and not row.endswith("\\|"):
        row = row[:-1]
    cells, cur, in_code = [], "", False
    k = 0
    while k < len(row):
        ch = row[k]
        if ch == "`":
            in_code = not in_code
        if ch == "\\" and k + 1 < len(row) and row[k + 1] == "|":
            cur += "\\|"
            k += 2
            continue
        if ch == "|" and not in_code:
            cells.append(cur.strip())
            cur = ""
        else:
            cur += ch
        k += 1
    cells.append(cur.strip())
    return cells


def align_of(cell: str) -> str:
    c = cell.strip()
    if c.startswith(":") and c.endswith(":"):
        return ' style="text-align:center"'
    if c.endswith(":"):
        return ' style="text-align:right"'
    return ""


def strip_tags(s: str) -> str:
    s = re.sub(r'<a class="anchor".*?</a>', "", s)
    return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


def relpath(dest: str, here: PurePosixPath) -> str:
    d = PurePosixPath(dest).parts
    h = here.parts if str(here) != "." else ()
    k = 0
    while k < len(h) and k < len(d) - 1 and h[k] == d[k]:
        k += 1
    return "/".join([".."] * (len(h) - k) + list(d[k:])) or "."


def image_size(p: Path) -> tuple[int, int] | None:
    try:
        with p.open("rb") as f:
            head = f.read(32)
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", head[16:24])
            return w, h
        if p.suffix == ".svg":
            txt = p.read_text(errors="ignore")[:500]
            m = re.search(r'width="(\d+)"[^>]*height="(\d+)"', txt)
            if m:
                return int(m.group(1)), int(m.group(2))
    except OSError:
        return None
    return None


# --- Site --------------------------------------------------------------------------------------


class Site:
    def __init__(self, out: Path, app_url: str = "/"):
        self.out = out
        self.app_url = app_url
        self.pages: dict[str, Page] = {}
        self.warnings: list[str] = []

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    def collect(self) -> None:
        for src in sorted(GUIDE.rglob("*.md")):
            rel = src.relative_to(GUIDE).as_posix()
            if rel in EXCLUDE or rel.startswith(("_site/", "tools/")):
                continue
            page = Page(src=src, rel=rel, out=out_path(rel))
            first = src.read_text(encoding="utf-8").lstrip().splitlines()[0]
            page.title = re.sub(r"^#\s+", "", first).strip()
            page.nav_title = nav_label(page.title)
            parts = rel.split("/")
            if rel == "README.md":
                page.kind, page.section, page.nav_title = "home", "Home", "Home"
            elif rel == "STYLE.md":
                page.kind, page.section = "style", "About this guide"
            elif rel == "glossary.md":
                page.kind, page.section = "glossary", "Glossary"
            elif parts[0] == "tutorials":
                role = parts[1][:-3]
                page.kind, page.section = "tutorial", dict(ROLES).get(role, role)
            elif parts[0] == "how-to":
                page.kind, page.section = "how-to", dict(ROLES).get(parts[1], parts[1])
            elif parts[0] == "getting-started":
                page.kind, page.section = "getting-started", "Getting started"
            elif parts[0] == "reference":
                page.kind, page.section = "reference", "Reference"
            elif parts[0] == "explanation":
                page.kind, page.section = "explanation", "Explanation"
            self.pages[rel] = page

    def readme_order(self, label: str) -> list[str]:
        """The how-tos the guide home lists under a role ("### <label>"), in order, including
        shared pages that live in another role's folder."""
        readme = GUIDE / "README.md"
        if not readme.exists():
            return []
        text = readme.read_text(encoding="utf-8")
        m = re.search(rf"^### {re.escape(label)}\s*$(.*?)(?=^##)", text, re.M | re.S)
        return re.findall(r"\]\((how-to/[\w-]+/[\w-]+\.md)", m.group(1)) if m else []

    def nav(self) -> list[tuple[str, list[str]]]:
        """[(group label, [page rel, …])]."""
        groups: list[tuple[str, list[str]]] = [("", ["README.md"])]

        def ordered(prefix: str, order: list[str]) -> list[str]:
            have = sorted(r for r in self.pages if r.startswith(prefix + "/"))
            first = [f"{prefix}/{s}.md" for s in order if f"{prefix}/{s}.md" in self.pages]
            return first + [r for r in have if r not in first]

        groups.append(("Getting started", ordered("getting-started", SECTION_ORDER["getting-started"])))
        for role, label in ROLES:
            items = []
            tut = f"tutorials/{role}.md"
            if tut in self.pages:
                items.append(tut)
            listed = [r for r in self.readme_order(label) if r in self.pages]
            rest = sorted(
                (r for r in self.pages if r.startswith(f"how-to/{role}/") and r not in listed),
                key=lambda r: self.pages[r].nav_title,
            )
            items += list(dict.fromkeys(listed)) + rest
            groups.append((label, items))
        groups.append(("Reference", ordered("reference", SECTION_ORDER["reference"]) + ["glossary.md"]))
        groups.append(("Explanation", ordered("explanation", SECTION_ORDER["explanation"])))
        return groups

    def render_all(self) -> None:
        for page in self.pages.values():
            r = Renderer(page, self)
            page.title = ""
            lines = page.src.read_text(encoding="utf-8").splitlines()
            page.html = r.blocks(lines)
            page.text = re.sub(r"\s+", " ", strip_tags(re.sub(r"<(pre|table)[\s\S]*?</\1>", " ", page.html)))
            if page.kind == "home":
                page.html = home_cards(page.html)

    def write(self) -> None:
        if self.out.exists():
            shutil.rmtree(self.out)
        self.out.mkdir(parents=True)
        shutil.copytree(GUIDE / "images", self.out / "images")
        (self.out / "assets").mkdir()
        for asset in ("site.css", "site.js"):
            shutil.copy(ASSETS / asset, self.out / "assets" / asset)
        shutil.copy(ASSETS / "favicon.svg", self.out / "assets" / "favicon.svg")
        groups = self.nav()
        role_dir = {label: role for role, label in ROLES}
        flat = [
            r
            for label, items in groups
            for r in items
            if label not in role_dir or not r.startswith("how-to/") or r.startswith(f"how-to/{role_dir[label]}/")
        ]
        index = []
        for rel, page in self.pages.items():
            index.append(
                {
                    "t": page.title,
                    "u": page.out,
                    "s": page.section if page.kind != "tutorial" else f"{page.section} · Tutorial",
                    "h": [[t, i] for t, i in page.headings],
                    "x": page.text[:6000],
                }
            )
            target = self.out / page.out
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(self.layout(page, groups, flat), encoding="utf-8")
        (self.out / "assets" / "search-index.js").write_text(
            "window.GUIDE_INDEX=" + json.dumps(index, ensure_ascii=False, separators=(",", ":")) + ";\n",
            encoding="utf-8",
        )
        (self.out / "assets" / "search-index.json").write_text(
            json.dumps(index, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
        )

    # Layout --------------------------------------------------------------------------------

    def layout(self, page: Page, groups, flat) -> str:
        here = PurePosixPath(page.out).parent
        root = relpath("x", here)[:-1]  # "../../" or ""
        href = lambda rel: relpath(self.pages[rel].out, here)  # noqa: E731

        nav_html = []
        for label, items in groups:
            if not items:
                continue
            links = []
            for rel in items:
                p = self.pages[rel]
                cur = ' aria-current="page"' if rel == page.rel else ""
                tag = '<span class="pill">Tutorial</span>' if p.kind == "tutorial" else ""
                title = "Start here" if p.kind == "tutorial" else p.nav_title
                links.append(f'<li><a href="{href(rel)}"{cur}>{html.escape(title)}{tag}</a></li>')
            if not label:
                nav_html.append(f'<ul class="nav-top">{"".join(links)}</ul>')
                continue
            is_role = label in dict(ROLES).values()
            open_ = " open" if (page.rel in items or not is_role) else ""
            icon = ROLE_ICON.get(label, "")
            nav_html.append(
                f'<details class="nav-group{" nav-role" if is_role else ""}"{open_}><summary>{icon}<span>{html.escape(label)}</span></summary>'
                f'<ul>{"".join(links)}</ul></details>'
            )

        toc = ""
        if page.kind != "home" and len([t for t in page.toc if t[0] == 2]) >= 2:
            entries = "".join(
                f'<li class="toc-l{lvl}"><a href="#{hid}">{html.escape(text)}</a></li>' for lvl, hid, text in page.toc
            )
            toc = f'<aside class="toc" aria-label="On this page"><p class="toc-title">On this page</p><ul>{entries}</ul></aside>'

        pager = ""
        if page.rel in flat:
            k = flat.index(page.rel)
            prev_ = flat[k - 1] if k > 0 else None
            next_ = flat[k + 1] if k + 1 < len(flat) else None
            parts = []
            if prev_:
                parts.append(
                    f'<a class="pager-prev" href="{href(prev_)}"><span>Previous</span>{html.escape(self.pages[prev_].nav_title)}</a>'
                )
            if next_:
                parts.append(
                    f'<a class="pager-next" href="{href(next_)}"><span>Next</span>{html.escape(self.pages[next_].nav_title)}</a>'
                )
            pager = f'<nav class="pager" aria-label="Previous and next page">{"".join(parts)}</nav>'

        crumbs = ""
        if page.kind != "home":
            kind = {"how-to": "How-to guide", "tutorial": "Tutorial"}.get(page.kind, "")
            bits = [f'<a href="{root}index.html">Guide</a>', html.escape(page.section)]
            if kind:
                bits.append(kind)
            crumbs = '<nav class="crumbs" aria-label="Breadcrumb">' + '<span aria-hidden="true">/</span>'.join(
                f"<span>{b}</span>" for b in bits
            ) + "</nav>"

        title = "PathCreators guide" if page.kind == "home" else f"{page.title} · PathCreators guide"
        desc = html.escape(page.text[:160])
        body_cls = f"kind-{page.kind}" + (" has-toc" if toc else "")
        back = ""
        if self.app_url:
            back = (
                f'<a class="back-app" href="{html.escape(self.app_url)}">'
                '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5M12 19l-7-7 7-7"/></svg>'
                "<span>Back to PathCreators</span></a>"
            )
        return TEMPLATE.format(
            back=back,
            title=html.escape(title),
            desc=desc,
            root=root,
            nav="".join(nav_html),
            crumbs=crumbs,
            content=page.html,
            toc=toc,
            pager=pager,
            body_cls=body_cls,
        )


ROLE_ICON = {
    "Builder": '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="m16 18 6-6-6-6M8 6l-6 6 6 6"/></svg>',
    "Team member": '<svg aria-hidden="true" viewBox="0 0 24 24"><circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/></svg>',
    "Team leader": '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="M4 22V4a1 1 0 0 1 1-1h11l-2 4 2 4H5"/></svg>',
    "Organiser": '<svg aria-hidden="true" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="17" rx="2"/><path d="M8 2v4M16 2v4M3 10h18"/></svg>',
    "Admin": '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="M12 2 4 5v6c0 5 3.4 9.4 8 11 4.6-1.6 8-6 8-11V5z"/></svg>',
}


def home_cards(body: str) -> str:
    """On the home page, turn each role (h3) under "Start here by role" into a card."""
    m = re.search(r'(<h2 id="start-here-by-role">.*?</h2>)(.*?)(?=<h2 |\Z)', body, re.S)
    if not m:
        return body
    head, rest = m.group(1), m.group(2)
    intro, _, cards_src = rest.partition("<h3 ")
    cards_src = "<h3 " + cards_src if cards_src else ""
    cards = re.split(r"(?=<h3 )", cards_src)
    out = []
    for c in cards:
        if not c.strip():
            continue
        name = strip_tags(re.search(r"<h3[^>]*>(.*?)</h3>", c, re.S).group(1))
        icon = ROLE_ICON.get(name, "")
        out.append(f'<section class="role-card"><span class="role-icon">{icon}</span>{c}</section>')
    grid = f'{head}{intro}<div class="role-grid">{"".join(out)}</div>'
    body = body[: m.start()] + grid + body[m.end() :]
    # The first paragraph after the h1 is the lede.
    body = re.sub(r"(</h1>\s*)<p>", r'\1<p class="lede">', body, count=1)
    return body


TEMPLATE = """<!doctype html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{desc}">
<link rel="icon" href="{root}assets/favicon.svg" type="image/svg+xml">
<script>(function(){{try{{var t=localStorage.getItem('pc-guide-theme');if(!t)t=matchMedia('(prefers-color-scheme: light)').matches?'light':'dark';document.documentElement.className=t;}}catch(e){{document.documentElement.className='dark';}}}})();</script>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Plus+Jakarta+Sans:wght@500;600;700&display=swap">
<link rel="stylesheet" href="{root}assets/site.css">
</head>
<body class="{body_cls}">
<a class="skip" href="#main">Skip to content</a>
<header class="topbar">
  <button class="icon-btn menu-btn" type="button" aria-label="Open the guide menu" aria-expanded="false" aria-controls="sidebar"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16M4 12h16M4 18h16"/></svg></button>
  {back}
  <a class="brand" href="{root}index.html"><span class="tile" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M7 17 17 7M8 7h9v9"/></svg></span><span class="brand-name">PathCreators</span><span class="brand-tag">Guide</span></a>
  <div class="search" role="search">
    <label class="sr-only" for="q">Search the guide</label>
    <svg class="search-icon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
    <input id="q" type="search" placeholder="Search the guide" autocomplete="off" spellcheck="false" role="combobox" aria-expanded="false" aria-controls="results" aria-autocomplete="list">
    <kbd class="search-kbd" aria-hidden="true">/</kbd>
    <div id="results" class="results" role="listbox" aria-label="Search results" hidden></div>
    <p class="sr-only" id="results-status" role="status" aria-live="polite"></p>
  </div>
  <button class="icon-btn theme-btn" type="button" aria-label="Switch to light theme"><svg class="i-sun" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg><svg class="i-moon" viewBox="0 0 24 24" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg></button>
</header>
<div class="scrim" hidden></div>
<div class="layout">
  <nav id="sidebar" class="sidebar" aria-label="Guide">{nav}</nav>
  <main id="main" tabindex="-1">
    <article class="doc">
      {crumbs}
      {content}
    </article>
    {pager}
    <footer class="foot"><p>PathCreators user guide. Screens show demo data only.</p></footer>
  </main>
  {toc}
</div>
<dialog class="lightbox" aria-modal="true" aria-labelledby="lb-title" aria-describedby="lb-caption">
  <div class="lb-top">
    <h2 id="lb-title" class="lb-title">Screenshot <span class="lb-count">1 of 1</span></h2>
    <button class="lb-btn lb-close" type="button" aria-label="Close the screenshot viewer"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg></button>
  </div>
  <div class="lb-stage">
    <button class="lb-btn lb-nav lb-prev" type="button" aria-label="Previous screenshot"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg></button>
    <div class="lb-frame"><img class="lb-img" alt=""></div>
    <button class="lb-btn lb-nav lb-next" type="button" aria-label="Next screenshot"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg></button>
  </div>
  <p id="lb-caption" class="lb-caption" aria-live="polite"><span class="lb-context"></span><span class="lb-alt"></span></p>
</dialog>
<script src="{root}assets/search-index.js" defer></script>
<script src="{root}assets/site.js" defer></script>
</body>
</html>
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=GUIDE / "_site")
    ap.add_argument("--strict", action="store_true", help="fail on any warning")
    ap.add_argument(
        "--app-url",
        default="/",
        help='where "Back to PathCreators" in the header goes (default /, the app the guide is '
        "served with); an empty value leaves the link out",
    )
    args = ap.parse_args(argv)
    site = Site(args.out.resolve(), app_url=args.app_url)
    site.collect()
    site.render_all()
    site.write()
    for w in site.warnings:
        print("warning:", w, file=sys.stderr)
    print(f"Built {len(site.pages)} pages into {site.out}")
    return 1 if (args.strict and site.warnings) else 0


if __name__ == "__main__":
    sys.exit(main())
