#!/usr/bin/env python3
"""Regenerate the progress sections of docs/plan/index.md.

Structure: Epic → Story → Task.

Source of truth
  - Task status, in docs/plan/epics/E*.md:
        # E06 — Epic title
        ### E06.S2 — Story title
        **Sprint:** S2 · **Delivers:** … · **Estimate:** 9.5d
        - [ ] **E06.S2.T3** Task title · 3d · deps: …
    [ ] = to do, [~] = in progress, [x] = done.
  - Sprint plan, in docs/plan/sprints.md: "## S2 — goal" headings, an optional
    "**Milestone:** M1" line, and "- E06.S2 — …" story lines.

Progress is effort-weighted (ideal days). In-progress tasks count as half done
for the percentage and are drawn with a separate shade in the bar.

Usage:  python3 docs/plan/tools/update_progress.py [--check]
  --check  exit 1 if index.md is out of date (for CI / pre-commit).
"""
from __future__ import annotations

import datetime as _dt
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

PLAN = Path(__file__).resolve().parent.parent
EPICS = PLAN / "epics"
SPRINTS = PLAN / "sprints.md"
INDEX = PLAN / "index.md"

START = "<!-- progress:start -->"
END = "<!-- progress:end -->"

EPIC_RE = re.compile(r"^# (?P<id>E\d{2}) — (?P<title>.+)$")
STORY_RE = re.compile(r"^### (?P<id>E\d{2}\.S\d+) — (?P<title>.+)$")
STORY_SPRINT_RE = re.compile(r"^\*\*Sprint:\*\* (?P<s>S\d+)")
TASK_RE = re.compile(
    r"^- \[(?P<st>[ xX~])\] \*\*(?P<id>E\d{2}\.S\d+\.T\d+)\*\* (?P<title>.+?) · (?P<est>\d+(?:\.\d+)?)d\b"
)
SPRINT_RE = re.compile(r"^## (?P<id>S\d+) — (?P<goal>.+)$")
MILESTONE_RE = re.compile(r"^\*\*Milestone:\*\* (?P<m>M\d+)")
SPRINT_STORY_RE = re.compile(r"^- (?P<id>E\d{2}\.S\d+)\b")

BAR_WIDTH = 20


@dataclass
class Task:
    id: str
    title: str
    est: float
    status: str  # todo | doing | done


@dataclass
class Story:
    id: str
    title: str
    epic: str
    sprint: str | None = None
    tasks: list[Task] = field(default_factory=list)


@dataclass
class Epic:
    id: str
    title: str
    file: str
    stories: list[Story] = field(default_factory=list)

    @property
    def tasks(self) -> list[Task]:
        return [t for s in self.stories for t in s.tasks]


@dataclass
class Sprint:
    id: str
    goal: str
    milestone: str | None = None
    story_ids: list[str] = field(default_factory=list)


def fail(msg: str) -> None:
    sys.exit(f"update_progress: {msg}")


def parse_epics() -> tuple[list[Epic], dict[str, Story]]:
    epics: list[Epic] = []
    stories: dict[str, Story] = {}
    seen_tasks: set[str] = set()
    for path in sorted(EPICS.glob("E*.md")):
        epic: Epic | None = None
        story: Story | None = None
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if epic is None and (m := EPIC_RE.match(line)):
                epic = Epic(m["id"], m["title"].strip(), path.name)
            elif (m := STORY_RE.match(line)):
                if epic is None or not m["id"].startswith(epic.id + "."):
                    fail(f"{path.name}:{n}: story {m['id']} outside its epic")
                if m["id"] in stories:
                    fail(f"duplicate story {m['id']}")
                story = Story(m["id"], m["title"].strip(), epic.id)
                stories[story.id] = story
                epic.stories.append(story)
            elif story and (m := STORY_SPRINT_RE.match(line)):
                story.sprint = m["s"]
            elif (m := TASK_RE.match(line)):
                if story is None or not m["id"].startswith(story.id + "."):
                    fail(f"{path.name}:{n}: task {m['id']} outside its story")
                if m["id"] in seen_tasks:
                    fail(f"duplicate task {m['id']}")
                seen_tasks.add(m["id"])
                st = {" ": "todo", "~": "doing"}.get(m["st"], "done")
                story.tasks.append(Task(m["id"], m["title"].replace("**", "").strip(), float(m["est"]), st))
        if epic is None:
            fail(f"{path.name}: missing '# Exx — Title' heading")
        epics.append(epic)
    return epics, stories


def parse_sprints() -> list[Sprint]:
    sprints: list[Sprint] = []
    cur: Sprint | None = None
    for line in SPRINTS.read_text(encoding="utf-8").splitlines():
        if m := SPRINT_RE.match(line):
            cur = Sprint(m["id"], m["goal"].strip())
            sprints.append(cur)
        elif cur and (m := MILESTONE_RE.match(line)):
            cur.milestone = m["m"]
        elif cur and (m := SPRINT_STORY_RE.match(line)):
            cur.story_ids.append(m["id"])
    return sprints


def stats(ts: list[Task]) -> dict:
    total = sum(t.est for t in ts)
    done = sum(t.est for t in ts if t.status == "done")
    doing = sum(t.est for t in ts if t.status == "doing")
    return {
        "n": len(ts),
        "n_done": sum(t.status == "done" for t in ts),
        "n_doing": sum(t.status == "doing" for t in ts),
        "total": total,
        "done": done,
        "doing": doing,
        "pct": 0.0 if total == 0 else (done + doing / 2) / total * 100,
    }


def bar(s: dict) -> str:
    if s["total"] == 0:
        return "░" * BAR_WIDTH
    full = round(s["done"] / s["total"] * BAR_WIDTH)
    half = round((s["done"] + s["doing"]) / s["total"] * BAR_WIDTH) - full
    return "█" * full + "▒" * half + "░" * (BAR_WIDTH - full - half)


def status_word(s: dict) -> str:
    if s["n"] and s["n_done"] == s["n"]:
        return "✅ Done"
    if s["n_done"] or s["n_doing"]:
        return "🔄 In progress"
    return "⏳ Not started"


def d(x: float) -> str:
    return f"{x:g}"


def render(epics: list[Epic], stories: dict[str, Story], sprints: list[Sprint]) -> tuple[str, list[str]]:
    warnings: list[str] = []
    planned: dict[str, str] = {}
    for sp in sprints:
        for sid in sp.story_ids:
            if sid not in stories:
                fail(f"sprints.md references unknown story {sid}")
            if sid in planned:
                fail(f"story {sid} is planned in both {planned[sid]} and {sp.id}")
            planned[sid] = sp.id
    for s in stories.values():
        if s.id not in planned:
            warnings.append(f"**{s.id}** {s.title} is not in any sprint")
        elif s.sprint and s.sprint != planned[s.id]:
            warnings.append(f"**{s.id}** says `{s.sprint}` in its epic file but is planned in `{planned[s.id]}` in sprints.md")

    all_tasks = [t for e in epics for t in e.tasks]
    ov = stats(all_tasks)
    st_done = sum(1 for s in stories.values() if s.tasks and all(t.status == "done" for t in s.tasks))
    out = [
        f"_Last regenerated: {_dt.date.today().isoformat()} · effort-weighted (ideal days) · "
        "█ done · ▒ in progress · ░ to do_",
        "",
        "### Overall",
        "",
        f"`{bar(ov)}` **{ov['pct']:.0f}%** · {st_done}/{len(stories)} stories done · "
        f"{ov['n_done']}/{ov['n']} tasks done, {ov['n_doing']} in progress · {d(ov['done'])}/{d(ov['total'])} ideal days",
        "",
        "### Milestones",
        "",
        "| Milestone | By end of | Progress | % | Stories done |",
        "| --- | --- | --- | ---: | ---: |",
    ]
    acc: list[Story] = []
    for sp in sprints:
        acc += [stories[i] for i in sp.story_ids]
        if sp.milestone:
            s = stats([t for x in acc for t in x.tasks])
            sd = sum(1 for x in acc if x.tasks and all(t.status == "done" for t in x.tasks))
            out.append(f"| **{sp.milestone}** | {sp.id} | `{bar(s)}` | {s['pct']:.0f}% | {sd}/{len(acc)} |")
    out += ["", "### Sprints", "",
            "| Sprint | Goal | Progress | % | Stories | Effort (d) | Status |",
            "| --- | --- | --- | ---: | ---: | ---: | --- |"]
    for sp in sprints:
        ss = [stories[i] for i in sp.story_ids]
        s = stats([t for x in ss for t in x.tasks])
        sd = sum(1 for x in ss if x.tasks and all(t.status == "done" for t in x.tasks))
        ms = f" · **{sp.milestone}**" if sp.milestone else ""
        anchor = re.sub(r"[^\w\- ]", "", f"{sp.id} — {sp.goal}".lower()).replace(" ", "-")
        out.append(f"| [{sp.id}](./sprints.md#{anchor}) | {sp.goal}{ms} | `{bar(s)}` | {s['pct']:.0f}% | "
                   f"{sd}/{len(ss)} | {d(s['total'])} | {status_word(s)} |")
    out += ["", "### Epics", "",
            "| Epic | Progress | % | Stories | Effort (d) | Status |",
            "| --- | --- | --- | ---: | ---: | --- |"]
    for e in epics:
        s = stats(e.tasks)
        sd = sum(1 for x in e.stories if x.tasks and all(t.status == "done" for t in x.tasks))
        out.append(f"| [{e.id} — {e.title}](./epics/{e.file}) | `{bar(s)}` | {s['pct']:.0f}% | "
                   f"{sd}/{len(e.stories)} | {d(s['total'])} | {status_word(s)} |")
    out += ["", "### Stories", "", "<details><summary>All stories, in delivery order (click to expand)</summary>", "",
            "| Story | Sprint | Progress | % | Tasks | Status |",
            "| --- | --- | --- | ---: | ---: | --- |"]
    order = [stories[i] for sp in sprints for i in sp.story_ids] + [s for s in stories.values() if s.id not in planned]
    epic_file = {e.id: e.file for e in epics}
    for st in order:
        s = stats(st.tasks)
        out.append(f"| [{st.id} — {st.title}](./epics/{epic_file[st.epic]}) | {planned.get(st.id, '—')} | `{bar(s)}` | "
                   f"{s['pct']:.0f}% | {s['n_done']}/{s['n']} | {status_word(s)} |")
    out += ["", "</details>", ""]

    doing = [(st, t) for st in stories.values() for t in st.tasks if t.status == "doing"]
    out += ["### In progress now", ""]
    out += [f"- **{t.id}** {t.title} _(story {st.id})_" for st, t in doing] or ["_Nothing in progress._"]
    out.append("")
    if warnings:
        out += ["### ⚠️ Plan warnings", "", *[f"- {w}" for w in warnings], ""]
    return "\n".join(out), warnings


def main() -> int:
    epics, stories = parse_epics()
    sprints = parse_sprints()
    generated, warnings = render(epics, stories, sprints)

    text = INDEX.read_text(encoding="utf-8")
    if START not in text or END not in text:
        fail(f"index.md must contain {START} and {END}")
    head, rest = text.split(START, 1)
    _, tail = rest.split(END, 1)
    new = f"{head}{START}\n{generated}\n{END}{tail}"

    if "--check" in sys.argv:
        strip = lambda s: re.sub(r"_Last regenerated: [^·]+·", "", s)
        if strip(new) != strip(text):
            print("index.md is out of date; run python3 docs/plan/tools/update_progress.py")
            return 1
        return 0

    INDEX.write_text(new, encoding="utf-8")
    n_tasks = sum(len(s.tasks) for s in stories.values())
    print(f"index.md updated: {len(epics)} epics, {len(stories)} stories, {n_tasks} tasks, {len(sprints)} sprints")
    for w in warnings:
        print("warning:", w.replace("**", "").replace("`", ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
