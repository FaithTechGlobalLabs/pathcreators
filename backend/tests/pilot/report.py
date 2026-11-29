"""Write a pilot run's results: ``<run>.json`` (everything, for later runs to compare) and
``<run>.md`` (the summary the metrics review reads). Names only, never secret values: the
collectors read no credential columns and the timeline holds no tokens."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tests.pilot.metrics import MetricResult
from tests.pilot.timeline import Timeline

RUN_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$")


def overall(results: Sequence[MetricResult]) -> str:
    if any(r.passed is False for r in results):
        return "FAIL"
    if any(r.passed is None and r.id != "M-6" for r in results):
        return "INCOMPLETE"
    return "PASS"


def build(
    run_id: str, results: Sequence[MetricResult], timeline: Timeline | None
) -> dict[str, Any]:
    return {
        "run": run_id,
        "generated_at": datetime.now(UTC).isoformat(),
        "verdict": overall(results),
        "metrics": [r.to_dict() for r in results],
        "timeline": timeline.to_dict() if timeline is not None else None,
    }


def _cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def markdown(data: dict[str, Any]) -> str:
    lines = [
        f"# Pilot run `{data['run']}`",
        "",
        f"Generated {data['generated_at']} by `tests/pilot`. Verdict: **{data['verdict']}**.",
        "",
    ]
    timeline = data.get("timeline")
    if timeline:
        lines += [
            f"Mode: `{timeline['mode']}`. Event `{timeline.get('event_id')}`.",
            "",
        ]
    lines += [
        "| Metric | Target | Result | Verdict |",
        "| --- | --- | --- | --- |",
    ]
    for m in data["metrics"]:
        lines.append(
            f"| **{m['id']}** {_cell(m['title'])} | {_cell(m['target'])} | "
            f"{_cell(m['display'])} | {m['verdict']} |"
        )
    lines += ["", "## How each was measured", ""]
    for m in data["metrics"]:
        lines.append(f"- **{m['id']}**: {m['method']}")
        for note in m.get("notes", []):
            lines.append(f"  - Note: {note}")
    if timeline:
        if timeline["milestones"]:
            lines += ["", "## Schedule (wall clock)", "", "| Milestone | At |", "| --- | --- |"]
            lines += [f"| {k} | {v} |" for k, v in timeline["milestones"].items()]
        if timeline["installs"]:
            lines += [
                "",
                "## Installs (M-2)",
                "",
                "| Persona | Device | Method | Seconds |",
                "| --- | --- | --- | --- |",
            ]
            for i in timeline["installs"]:
                secs = f"{i['seconds']:.1f}" if i["seconds"] is not None else "not finished"
                lines.append(
                    f"| {i['persona']} | {_cell(i['os'])} | {_cell(i['method'])} | {secs} |"
                )
        if timeline["incidents"]:
            lines += [
                "",
                "## Incidents",
                "",
                "| Incident | Injected | Detected (by) | Resolved | Resolution |",
                "| --- | --- | --- | --- | --- |",
            ]
            for i in timeline["incidents"]:
                if i["skipped"]:
                    lines.append(f"| {i['kind']} | not injected: {_cell(i['skipped'])} | | | |")
                    continue
                lines.append(
                    f"| {i['kind']} | {i['injected_at']} | {i['detected_at']} "
                    f"({_cell(i['detected_by'])}) | {i['resolved_at']} | {_cell(i['resolution'])} |"
                )
        if timeline["observations"]:
            lines += ["", "## Observer notes", ""]
            lines += [
                f"- {o['at']} **{o['observer']}**: {o['text']}" for o in timeline["observations"]
            ]
        failed = [s for s in timeline["steps"] if s["ok"] is False]
        if failed:
            lines += ["", "## Steps that failed", ""]
            lines += [f"- {s['persona']} / {s['phase']} / {s['name']}: {s['note']}" for s in failed]
    lines += ["", "The full evidence for every metric is in the JSON file next to this one.", ""]
    return "\n".join(lines)


def write(
    out_dir: Path, run_id: str, results: Sequence[MetricResult], timeline: Timeline | None
) -> tuple[Path, Path]:
    if not RUN_ID.match(run_id):
        raise ValueError(f"run id {run_id!r}: lower-case letters, digits, '.', '_' and '-' only")
    out_dir.mkdir(parents=True, exist_ok=True)
    data = build(run_id, results, timeline)
    json_path, md_path = out_dir / f"{run_id}.json", out_dir / f"{run_id}.md"
    json_path.write_text(json.dumps(data, indent=2, default=str) + "\n")
    md_path.write_text(markdown(data))
    return json_path, md_path
