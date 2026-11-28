#!/usr/bin/env python3
"""Dependency graph and agent-dispatch helper for the PathCreators plan.

Reads (single source of truth, no extra data files):
  docs/plan/epics/E*.md   stories ("### Exx.Sn — Title"), their
                          "**Depends on:** …  · **Zones:** …" line, and tasks
                          "- [ ] **Exx.Sn.Tm** Title · 2d · deps: …"
  docs/plan/sprints.md    sprint per story (via the epic files' **Sprint:** line)
  docs/plan/zones.md      zone registry table (zone | type | paths | rule)

Commands:
  render  (default)  validate, then write the generated part of
                     docs/plan/dependencies.md and docs/plan/dependencies.json
  check              validate only; non-zero exit on errors (use in CI)
  ready [--json] [--agents N]
                     what the orchestrator may dispatch *now*: stories whose
                     dependencies are merged, that are not running, and whose
                     exclusive zones are free (greedy, by critical-path priority).
                     For running stories, lists their next ready tasks.

Status comes from the task checkboxes on main: [ ] todo, [~] in progress, [x] done.
A story is "running" if any task is [~] (or some but not all are [x]); it then
holds all of its exclusive zones until every task is [x].
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

PLAN = Path(__file__).resolve().parent.parent
EPICS = PLAN / "epics"
ZONES_MD = PLAN / "zones.md"
DEPS_MD = PLAN / "dependencies.md"
DEPS_JSON = PLAN / "dependencies.json"
START, END = "<!-- dag:start -->", "<!-- dag:end -->"

EPIC_RE = re.compile(r"^# (?P<id>E\d{2}) — (?P<title>.+)$")
STORY_RE = re.compile(r"^### (?P<id>E\d{2}\.S\d+) — (?P<title>.+)$")
SPRINT_RE = re.compile(r"^\*\*Sprint:\*\* (?P<s>S\d+).*?\*\*Estimate:\*\* (?P<est>[\d.]+)d")
DEPZ_RE = re.compile(r"^\*\*Depends on:\*\* (?P<deps>.+?) · \*\*Zones:\*\* (?P<zones>.+)$")
TASK_RE = re.compile(
    r"^- \[(?P<st>[ xX~])\] \*\*(?P<id>E\d{2}\.S\d+\.T\d+)\*\* (?P<title>.+?) · (?P<est>[\d.]+)d · deps: (?P<deps>.+)$"
)
REF_RE = re.compile(r"^E\d{2}\.S\d+(\.T\d+)?$")


@dataclass
class Task:
    id: str
    title: str
    est: float
    status: str
    deps: list[str]


@dataclass
class Story:
    id: str
    title: str
    epic: str
    epic_title: str
    file: str
    sprint: str = ""
    est: float = 0.0
    deps: list[str] = field(default_factory=list)
    zones: list[str] = field(default_factory=list)
    tasks: list[Task] = field(default_factory=list)

    @property
    def status(self) -> str:
        st = {t.status for t in self.tasks}
        if st == {"done"}:
            return "done"
        if "doing" in st or "done" in st:
            return "running"
        return "todo"


def split_list(s: str) -> list[str]:
    s = s.strip()
    return [] if s in ("—", "-", "") else [x.strip() for x in s.split(",") if x.strip()]


def load() -> tuple[dict[str, Story], dict[str, Task], dict[str, dict], list[str]]:
    errors: list[str] = []
    stories: dict[str, Story] = {}
    tasks: dict[str, Task] = {}
    for path in sorted(EPICS.glob("E*.md")):
        epic_id = epic_title = ""
        cur: Story | None = None
        for line in path.read_text(encoding="utf-8").splitlines():
            if (m := EPIC_RE.match(line)) and not epic_id:
                epic_id, epic_title = m["id"], m["title"].strip()
            elif m := STORY_RE.match(line):
                cur = Story(m["id"], m["title"].strip(), epic_id, epic_title, path.name)
                stories[cur.id] = cur
            elif cur and (m := SPRINT_RE.match(line)):
                cur.sprint, cur.est = m["s"], float(m["est"])
            elif cur and (m := DEPZ_RE.match(line)):
                cur.deps, cur.zones = split_list(m["deps"]), split_list(m["zones"])
            elif cur and (m := TASK_RE.match(line)):
                st = {" ": "todo", "~": "doing"}.get(m["st"], "done")
                t = Task(m["id"], m["title"].replace("**", "").strip(), float(m["est"]), st, split_list(m["deps"]))
                cur.tasks.append(t)
                tasks[t.id] = t

    zones: dict[str, dict] = {}
    for line in ZONES_MD.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 4 and cells[1] in ("exclusive", "serial-merge", "derived", "orchestrator-only"):
            zones[cells[0]] = {"type": cells[1], "paths": cells[2], "rule": cells[3]}
    return stories, tasks, zones, errors


def sprint_no(s: str) -> int:
    return int(s[1:]) if s else 99


def validate(stories, tasks, zones) -> list[str]:
    errs: list[str] = []
    for s in stories.values():
        if not s.sprint:
            errs.append(f"{s.id}: missing **Sprint:** line")
        for d in s.deps:
            if not REF_RE.match(d) or (d not in stories and d not in tasks):
                errs.append(f"{s.id}: unknown dependency '{d}'")
            else:
                ds = stories[d] if d in stories else stories[d.rsplit(".", 1)[0]]
                if sprint_no(ds.sprint) > sprint_no(s.sprint):
                    errs.append(f"{s.id} ({s.sprint}) depends on {d} planned later ({ds.sprint})")
        for z in s.zones:
            if z not in zones:
                errs.append(f"{s.id}: zone '{z}' is not in zones.md")
            elif zones[z]["type"] != "exclusive":
                errs.append(f"{s.id}: zone '{z}' is {zones[z]['type']}, only exclusive zones are declared on stories")
        for t in s.tasks:
            for d in t.deps:
                if d not in tasks and d not in stories:
                    errs.append(f"{t.id}: unknown dependency '{d}'")
                elif not d.startswith(s.id + "."):
                    ds = stories[d] if d in stories else stories[d.rsplit(".", 1)[0]]
                    if sprint_no(ds.sprint) > sprint_no(s.sprint):
                        errs.append(f"{t.id} ({s.sprint}) depends on {d} planned later ({ds.sprint})")
    # cycles (story level, task refs lifted to their story)
    graph = story_graph(stories)
    state: dict[str, int] = {}

    def dfs(n: str, path: list[str]) -> None:
        state[n] = 1
        for m in graph[n]:
            if state.get(m) == 1:
                errs.append("cycle: " + " → ".join(path[path.index(m):] + [m]) if m in path else f"cycle via {m}")
            elif not state.get(m):
                dfs(m, path + [m])
        state[n] = 2

    for n in graph:
        if not state.get(n):
            dfs(n, [n])
    return errs


def story_of(ref: str) -> str:
    return ref if ref.count(".") == 1 else ref.rsplit(".", 1)[0]


def story_graph(stories) -> dict[str, set[str]]:
    """story -> set of stories it depends on (story deps + cross-story task deps)."""
    g: dict[str, set[str]] = {sid: set() for sid in stories}
    for s in stories.values():
        for d in s.deps:
            if story_of(d) in stories:
                g[s.id].add(story_of(d))
        for t in s.tasks:
            for d in t.deps:
                sd = story_of(d)
                if sd != s.id and sd in stories:
                    g[s.id].add(sd)
    return g


def ancestors(g) -> dict[str, set[str]]:
    memo: dict[str, set[str]] = {}

    def go(n: str) -> set[str]:
        if n not in memo:
            memo[n] = set()
            acc: set[str] = set()
            for m in g[n]:
                acc |= {m} | go(m)
            memo[n] = acc
        return memo[n]

    for n in g:
        go(n)
    return memo


def analyse(stories):
    g = story_graph(stories)
    anc = ancestors(g)
    order = sorted(stories, key=lambda x: (len(anc[x]), x))
    wave: dict[str, int] = {}
    finish: dict[str, float] = {}
    for sid in sorted(stories, key=lambda x: len(anc[x])):
        wave[sid] = 1 + max((wave[d] for d in g[sid]), default=0)
    # earliest finish (effort) along dependencies, for critical path
    for sid in sorted(stories, key=lambda x: wave[x]):
        finish[sid] = stories[sid].est + max((finish[d] for d in g[sid]), default=0.0)
    # remaining chain length *after* a story (priority for dispatch)
    succ: dict[str, set[str]] = defaultdict(set)
    for a, ds in g.items():
        for d in ds:
            succ[d].add(a)
    tail: dict[str, float] = {}
    for sid in sorted(stories, key=lambda x: -wave[x]):
        tail[sid] = stories[sid].est + max((tail[x] for x in succ[sid]), default=0.0)
    # critical path
    end = max(finish, key=finish.get)
    path = [end]
    while g[path[-1]]:
        path.append(max(g[path[-1]], key=lambda d: finish[d]))
    path.reverse()
    # transitive reduction for drawing
    reduced = {n: {d for d in ds if not any(d in anc[o] for o in ds if o != d)} for n, ds in g.items()}
    # zone conflicts between stories that are otherwise independent
    by_zone: dict[str, list[str]] = defaultdict(list)
    for s in stories.values():
        for z in s.zones:
            by_zone[z].append(s.id)
    conflicts: dict[tuple[str, str], list[str]] = defaultdict(list)
    for z, ids in by_zone.items():
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                if a not in anc[b] and b not in anc[a]:
                    conflicts[tuple(sorted((a, b)))].append(z)
    return g, anc, wave, finish, tail, path, reduced, by_zone, conflicts


def short(t: str, n: int = 38) -> str:
    t = t.replace('"', "'")
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def render(stories, tasks, zones) -> None:
    g, anc, wave, finish, tail, path, reduced, by_zone, conflicts = analyse(stories)
    waves: dict[int, list[str]] = defaultdict(list)
    for sid, w in wave.items():
        waves[w].append(sid)
    out: list[str] = []
    total = sum(s.est for s in stories.values())
    cp_len = finish[path[-1]]
    out += [
        "## Generated",
        "",
        f"_Generated by `python3 docs/plan/tools/dag.py`. Do not edit between the markers._ "
        f"{len(stories)} stories · {len(tasks)} tasks · {total:g} ideal days of work · "
        f"critical path {cp_len:g} ideal days across {len(path)} stories · max parallelism {max(len(v) for v in waves.values())} stories in one wave.",
        "",
        "### Story dependency chart (by wave)",
        "",
        "A **wave** is the earliest point a story can start, if every story before it finishes. Arrows mean \"must be merged before\" (redundant arrows are removed). Stories in the same wave may run in parallel **unless they share a zone** (see the conflict list). Gold = on the critical path.",
        "",
        "```mermaid",
        "flowchart LR",
    ]
    for w in sorted(waves):
        out.append(f'  subgraph W{w}["Wave {w}"]')
        out.append("    direction TB")
        for sid in sorted(waves[w]):
            s = stories[sid]
            nid = sid.replace(".", "_")
            out.append(f'    {nid}["<b>{sid}</b><br/>{short(s.title)}<br/><i>{s.sprint} · {s.est:g}d</i>"]')
        out.append("  end")
    for sid in sorted(reduced):
        for d in sorted(reduced[sid]):
            out.append(f"  {d.replace('.', '_')} --> {sid.replace('.', '_')}")
    out.append("  classDef crit fill:#e3a83f,stroke:#8a5a00,color:#0f1b2d")
    out.append("  classDef done fill:#2a9d8f,stroke:#1d6b62,color:#fff")
    out.append("  classDef run fill:#9ad1ff,stroke:#2c6ea3,color:#0f1b2d")
    out.append("  class " + ",".join(x.replace(".", "_") for x in path) + " crit")
    done = [s.id for s in stories.values() if s.status == "done"]
    run = [s.id for s in stories.values() if s.status == "running"]
    if done:
        out.append("  class " + ",".join(x.replace(".", "_") for x in done) + " done")
    if run:
        out.append("  class " + ",".join(x.replace(".", "_") for x in run) + " run")
    out += ["```", ""]

    # epic-level overview
    eg: dict[str, set[str]] = defaultdict(set)
    etitle = {s.epic: s.epic_title for s in stories.values()}
    for sid, ds in g.items():
        for d in ds:
            a, b = stories[d].epic, stories[sid].epic
            if a != b:
                eg[b].add(a)
    out += ["### Epic dependency overview", "", "```mermaid", "flowchart LR"]
    for e in sorted(etitle):
        out.append(f'  {e}["<b>{e}</b><br/>{short(etitle[e], 30)}"]')
    for b in sorted(eg):
        for a in sorted(eg[b]):
            out.append(f"  {a} --> {b}")
    out += ["```", ""]

    out += ["### Critical path", "", " → ".join(f"**{x}** ({stories[x].est:g}d)" for x in path), "",
            "Any delay on these stories delays launch. Give them first claim on agents.", ""]

    out += ["### Waves", "", "| Wave | Stories that may start in parallel (if zones allow) | Effort (d) |", "| --- | --- | ---: |"]
    for w in sorted(waves):
        ids = sorted(waves[w], key=lambda x: -tail[x])
        out.append(f"| {w} | " + ", ".join(f"{x}{' ⭐' if x in path else ''}" for x in ids) +
                   f" | {sum(stories[x].est for x in ids):g} |")
    out += ["", "⭐ = critical path.", ""]

    out += ["### Must not run together (zone conflicts)", "",
            "These pairs are independent by dependency, so they *could* be dispatched together, but they write the same zone. The orchestrator must run them one after the other (either order).", "",
            "| Story A | Story B | Shared zones |", "| --- | --- | --- |"]
    for (a, b), zs in sorted(conflicts.items()):
        out.append(f"| {a} — {short(stories[a].title, 44)} | {b} — {short(stories[b].title, 44)} | {', '.join(sorted(zs))} |")
    if not conflicts:
        out.append("| — | — | — |")
    out += ["", "### Zone writers", "", "| Zone | Stories that write it (in plan order) |", "| --- | --- |"]
    for z in sorted(by_zone):
        ids = sorted(by_zone[z], key=lambda x: (sprint_no(stories[x].sprint), wave[x], x))
        out.append(f"| `{z}` | {' → '.join(ids)} |")
    out += ["", "### Story table", "",
            "| Story | Sprint | Wave | Depends on | Zones | Effort (d) | Chain after (d) | Status |",
            "| --- | --- | ---: | --- | --- | ---: | ---: | --- |"]
    for sid in sorted(stories, key=lambda x: (wave[x], -tail[x], x)):
        s = stories[sid]
        out.append(f"| [{sid}](./epics/{s.file}) {short(s.title, 40)} | {s.sprint} | {wave[sid]} | "
                   f"{', '.join(s.deps) or '—'} | {', '.join(s.zones) or '—'} | {s.est:g} | {tail[sid]:g} | {s.status} |")
    out.append("")

    text = DEPS_MD.read_text(encoding="utf-8")
    head, rest = text.split(START, 1)
    _, foot = rest.split(END, 1)
    DEPS_MD.write_text(f"{head}{START}\n" + "\n".join(out) + f"\n{END}{foot}", encoding="utf-8")

    data = {
        "stories": [
            {
                "id": s.id, "title": s.title, "epic": s.epic, "sprint": s.sprint, "wave": wave[s.id],
                "estimate_days": s.est, "chain_after_days": tail[s.id], "critical": s.id in path,
                "depends_on": s.deps, "zones": s.zones, "status": s.status,
                "tasks": [{"id": t.id, "title": t.title, "estimate_days": t.est, "deps": t.deps, "status": t.status}
                          for t in s.tasks],
            }
            for s in sorted(stories.values(), key=lambda x: (wave[x.id], x.id))
        ],
        "zones": zones,
        "conflicts": [{"a": a, "b": b, "zones": sorted(z)} for (a, b), z in sorted(conflicts.items())],
        "critical_path": path,
    }
    DEPS_JSON.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"dependencies.md + dependencies.json written: {len(waves)} waves, critical path {cp_len:g}d, "
          f"{len(conflicts)} zone-conflict pairs")


def ref_done(ref: str, stories, tasks) -> bool:
    if ref in tasks:
        return tasks[ref].status == "done"
    return stories[ref].status == "done"


def ready(stories, tasks, as_json: bool, agents: int | None) -> None:
    _, _, wave, _, tail, path, *_ = analyse(stories)
    running = [s for s in stories.values() if s.status == "running"]
    held = {z: s.id for s in running for z in s.zones}

    def next_tasks(s: Story) -> list[Task]:
        return [t for t in s.tasks if t.status == "todo" and all(ref_done(d, stories, tasks) for d in t.deps)]

    cands = [s for s in stories.values() if s.status == "todo" and all(ref_done(d, stories, tasks) for d in s.deps)]
    cands.sort(key=lambda s: (s.id not in path, -tail[s.id], sprint_no(s.sprint), s.id))
    picked, blocked = [], []
    taken = dict(held)
    for s in cands:
        clash = [z for z in s.zones if z in taken]
        if clash:
            blocked.append((s, {z: taken[z] for z in clash}))
            continue
        if agents is not None and len(picked) >= agents:
            blocked.append((s, {"capacity": "no free agent"}))
            continue
        picked.append(s)
        for z in s.zones:
            taken[z] = s.id

    if as_json:
        print(json.dumps({
            "dispatch": [{"story": s.id, "zones": s.zones, "start_tasks": [t.id for t in next_tasks(s)]} for s in picked],
            "running": [{"story": s.id, "zones": s.zones, "next_tasks": [t.id for t in next_tasks(s)]} for s in running],
            "waiting_on_zone": [{"story": s.id, "blocked_by": why} for s, why in blocked],
        }, indent=2))
        return
    print("RUNNING (holding zones):")
    for s in running:
        nt = ", ".join(t.id for t in next_tasks(s)) or "— (waiting on a task dependency or review)"
        print(f"  {s.id}  zones[{', '.join(s.zones) or '—'}]  next: {nt}")
    if not running:
        print("  —")
    print("\nDISPATCH NOW (dependencies merged, zones free):")
    for s in picked:
        star = " ⭐" if s.id in path else ""
        print(f"  {s.id}{star}  {s.title}  zones[{', '.join(s.zones) or '—'}]  start: {', '.join(t.id for t in next_tasks(s))}")
    if not picked:
        print("  —")
    if blocked:
        print("\nREADY BUT WAITING (zone held or no agent):")
        for s, why in blocked:
            print(f"  {s.id}  " + ", ".join(f"{k} held by {v}" if k != "capacity" else v for k, v in why.items()))


def main() -> int:
    stories, tasks, zones, _ = load()
    errs = validate(stories, tasks, zones)
    cmd = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else "render"
    if errs:
        print("PLAN ERRORS:")
        for e in errs:
            print("  -", e)
        if cmd in ("render", "check"):
            return 1
    if cmd == "check":
        print(f"ok: {len(stories)} stories, {len(tasks)} tasks, no cycles, deps and zones valid")
        return 0
    if cmd == "ready":
        agents = None
        if "--agents" in sys.argv:
            agents = int(sys.argv[sys.argv.index("--agents") + 1])
        ready(stories, tasks, "--json" in sys.argv, agents)
        return 0
    render(stories, tasks, zones)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
