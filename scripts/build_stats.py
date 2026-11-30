#!/usr/bin/env python3
"""Numbers for the public "Built with AI" page (frontend/src/features/build-story).

Run from the repo root (`just build-stats`). Standard library only. It writes
frontend/src/features/build-story/build-stats.json, which the page imports at build time.
It never touches credits.json next to it: that file is edited by hand.

The page is marketing, so the JSON holds code-effort NUMBERS only: no file paths, no plan or
story text, no names, no emails. `assert_public` enforces that before anything is written.

Counting rules
==============

Lines of code
    Files tracked by git (`git ls-files`), counted by language. A line counts when it holds
    code: blank lines and comment-only lines are left out (Python docstrings too). Trailing
    comments on a code line still count the line. Comment detection is a practical scanner,
    not a full parser per language.

    Left out entirely: docs/**, every *.md file, spikes/** (throwaway experiments),
    generated code (frontend/src/api/generated/** and any file whose first lines say
    "GENERATED", "Code generated", "DO NOT EDIT" or "@generated"), lockfiles, vendored or
    third-party files (vendor/, third_party/, node_modules/, .venv/, the procrastinate schema
    dump), JSON of any kind (fixtures, snapshots, results, dashboards), fixtures/, testdata/,
    __snapshots__/, results/ and screenshots/ folders, images and the brand assets.

    Test code: anything under a tests/, test/, e2e/, __tests__/ or loadtest/ folder, and
    test_*.py, *_test.py, conftest.py, *_test.go, *.test.ts(x), *.spec.ts(x), *.tftest.hcl,
    test-*.sh. Everything else is product code.

Automated tests
    Counted by COLLECTING, never running: `pytest --collect-only -q` (backend),
    `vitest list` with real collection (frontend unit), `playwright test --list` (browser;
    every test is listed once per project, desktop and phone, as Playwright runs it), and
    `go test -list . ./...` (Creator CLI; Test functions only).

Effort
    Estimate: the sum of `estimate_days` over every story in docs/plan/dependencies.json,
    times 8 hours. Planned weeks: the critical path (the longest `chain_after_days`) / 5.
    Actual: elapsed wall-clock time from the first commit on main to the last
    (`git log main`), pauses included.

    The comparison is CALENDAR time only: planned calendar days (the planned weeks,
    rounded, x 7) / elapsed days, rounded DOWN to a sensible figure (see
    `calendar_speedup`). Engineer-hours are never divided by clock hours: agents worked in
    parallel and squash merges hide the work between commits, so no "active hours" figure
    from the history would be honest.

Delivery
    Commits on main; stories with status "done"; epics whose stories are all "done";
    security findings whose final disposition in docs/security/pre-pilot-review.md starts
    with "Fixed".
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import tokenize
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT = Path("frontend/src/features/build-story/build-stats.json")

HOURS_PER_DAY = 8
WORKDAYS_PER_WEEK = 5
DAYS_PER_WEEK = 7

# --- What counts as code --------------------------------------------------------------------

EXTENSIONS = {
    ".py": "Python",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".go": "Go",
    ".tf": "Terraform",
    ".hcl": "Terraform",
    ".sh": "Shell",
    ".bash": "Shell",
    ".yaml": "YAML",
    ".yml": "YAML",
    ".css": "CSS",
    ".html": "HTML",
    ".sql": "SQL",
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".ps1": "PowerShell",
}
FILENAMES = {"Dockerfile": "Dockerfile", "justfile": "Just"}

EXCLUDED_PREFIXES = ("docs/", "spikes/", "frontend/src/api/generated/")
EXCLUDED_DIRS = frozenset(
    {
        "node_modules",
        ".venv",
        "vendor",
        "third_party",
        "fixtures",
        "testdata",
        "__snapshots__",
        "results",
        "screenshots",
    }
)
LOCKFILES = frozenset(
    {"pnpm-lock.yaml", "package-lock.json", "yarn.lock", "uv.lock", "go.sum", "poetry.lock"}
)
# Third-party files copied in as they are.
VENDORED = re.compile(r"(^|/)procrastinate_[\d_]+_schema\.sql$")
GENERATED_MARK = re.compile(r"\bGENERATED\b|Code generated|DO NOT EDIT|@generated")
GENERATED_HEAD_LINES = 5

TEST_DIRS = frozenset({"tests", "test", "e2e", "__tests__", "loadtest"})
TEST_NAME = re.compile(
    r"^(test_.*\.py|.*_test\.py|conftest\.py|.*_test\.go|.*\.(test|spec)\.tsx?"
    r"|.*\.tftest\.hcl|test-.*\.sh)$"
)

# Comment syntax per language: (line markers, block (open, close) pairs, string quotes).
# Hash-style languages only drop whole comment lines: their quoting is too loose to scan.
WHOLE_LINE = {
    "Shell": ("#",),
    "YAML": ("#",),
    "Dockerfile": ("#",),
    "Just": ("#",),
    "PowerShell": ("#",),
}
SCANNED: dict[str, tuple[tuple[str, ...], tuple[tuple[str, str], ...], str]] = {
    "TypeScript": (("//",), (("/*", "*/"),), "'\"`"),
    "JavaScript": (("//",), (("/*", "*/"),), "'\"`"),
    "Go": (("//",), (("/*", "*/"),), "'\"`"),
    "CSS": ((), (("/*", "*/"),), "'\""),
    "Terraform": (("#", "//"), (("/*", "*/"),), '"'),
    "SQL": (("--",), (("/*", "*/"),), "'"),
    "HTML": ((), (("<!--", "-->"),), ""),
}


def is_excluded(path: str) -> bool:
    """Files that are never counted, whatever their language (see the module docstring)."""
    if path.startswith(EXCLUDED_PREFIXES):
        return True
    p = PurePosixPath(path)
    if p.suffix.lower() in {".md", ".json"} or p.name in LOCKFILES:
        return True
    if p.name.endswith(".lock.hcl") or VENDORED.search(path):
        return True
    return any(part in EXCLUDED_DIRS for part in p.parts[:-1])


def language_for(path: str, first_line: str = "") -> str | None:
    """The language a tracked file is written in, or None when it isn't counted as code."""
    p = PurePosixPath(path)
    if p.name in FILENAMES:
        return FILENAMES[p.name]
    if p.suffix:
        return EXTENSIONS.get(p.suffix.lower())
    if re.match(r"#!.*\b(ba|z)?sh\b", first_line):
        return "Shell"
    return None


def is_test_path(path: str) -> bool:
    p = PurePosixPath(path)
    return bool(TEST_NAME.match(p.name)) or any(part in TEST_DIRS for part in p.parts[:-1])


def is_generated(text: str) -> bool:
    head = "\n".join(text.splitlines()[:GENERATED_HEAD_LINES])
    return bool(GENERATED_MARK.search(head))


# --- Counting lines -------------------------------------------------------------------------


def count_python_lines(text: str) -> int:
    """Lines holding Python code: no blank lines, comments or docstrings."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return count_whole_line(text, ("#",))
    docstring_lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                end = body[0].end_lineno or body[0].lineno
                docstring_lines.update(range(body[0].lineno, end + 1))
    skip = {
        tokenize.COMMENT,
        tokenize.NL,
        tokenize.NEWLINE,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.ENCODING,
        tokenize.ENDMARKER,
    }
    code_lines: set[int] = set()
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type not in skip:
                code_lines.update(range(tok.start[0], tok.end[0] + 1))
    except (tokenize.TokenError, SyntaxError):
        return count_whole_line(text, ("#",))
    return len(code_lines - docstring_lines)


def count_whole_line(text: str, markers: Sequence[str]) -> int:
    """Non-blank lines that don't start with a comment marker."""
    count = 0
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith(tuple(markers)):
            count += 1
    return count


def count_scanned(
    text: str,
    line_markers: Sequence[str],
    blocks: Sequence[tuple[str, str]],
    quotes: str,
) -> int:
    """Lines with code outside comments, for languages with block comments and strings.

    A small scanner: it knows line comments, block comments and quoted strings (with
    backslash escapes; a string may span lines, like a template literal). Good enough to
    count lines; not a parser.
    """
    count = 0
    has_code = False
    in_block: str | None = None  # the closing marker we are waiting for
    in_string: str | None = None
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "\n":
            count += has_code
            has_code = False
            # Only a backtick string (template literal, Go raw string) runs over a line end;
            # closing the others here stops a stray apostrophe in JSX text from spilling over.
            if in_string is not None and in_string != "`":
                in_string = None
            i += 1
            continue
        if in_block is not None:
            if text.startswith(in_block, i):
                i += len(in_block)
                in_block = None
            else:
                i += 1
            continue
        if in_string is not None:
            has_code = has_code or not ch.isspace()
            if ch == "\\":
                i += 1 if text.startswith("\n", i + 1) else 2
                continue
            if ch == in_string:
                in_string = None
            i += 1
            continue
        if ch.isspace():
            i += 1
            continue
        if any(text.startswith(m, i) for m in line_markers):
            nl = text.find("\n", i)
            i = n if nl == -1 else nl
            continue
        block = next((b for b in blocks if text.startswith(b[0], i)), None)
        if block is not None:
            in_block = block[1]
            i += len(block[0])
            continue
        has_code = True
        if ch in quotes:
            in_string = ch
        i += 1
    count += has_code
    return count


def count_code_lines(text: str, language: str) -> int:
    if language == "Python":
        return count_python_lines(text)
    if language in WHOLE_LINE:
        return count_whole_line(text, WHOLE_LINE[language])
    line_markers, blocks, quotes = SCANNED[language]
    return count_scanned(text, line_markers, blocks, quotes)


# --- Scanning the repository ----------------------------------------------------------------


def tracked_files(root: Path) -> list[str]:
    out = run(["git", "ls-files", "-z"], cwd=root)
    return [f for f in out.split("\0") if f]


def scan_code(root: Path, files: Iterable[str]) -> dict[str, Any]:
    """Lines of code per language, split into product and test, plus the test file count."""
    totals: dict[str, dict[str, int]] = {}
    test_files = 0
    for path in files:
        if is_excluded(path):
            continue
        full = root / path
        if not full.is_file() or full.is_symlink():
            continue
        try:
            text = full.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        first = text.split("\n", 1)[0]
        language = language_for(path, first)
        if language is None or is_generated(text):
            continue
        lines = count_code_lines(text, language)
        kind = "test" if is_test_path(path) else "product"
        bucket = totals.setdefault(language, {"product": 0, "test": 0})
        bucket[kind] += lines
        test_files += kind == "test"
    languages = [
        {"name": name, "product": v["product"], "test": v["test"]}
        for name, v in sorted(totals.items(), key=lambda kv: -(kv[1]["product"] + kv[1]["test"]))
        if v["product"] + v["test"] > 0
    ]
    product = sum(lang["product"] for lang in languages)
    test = sum(lang["test"] for lang in languages)
    return {
        "languages": languages,
        "product_lines": product,
        "test_lines": test,
        "total_lines": product + test,
        "test_files": test_files,
    }


# --- Effort ---------------------------------------------------------------------------------


def round_down(value: float) -> int:
    """Round down to a figure people say: whole numbers under 10, then fives, then tens."""
    step = 1 if value < 10 else 5 if value < 100 else 10
    return int(value // step) * step


def calendar_speedup(planned_weeks: float, elapsed_seconds: int) -> int | None:
    """How many times sooner than planned, in calendar time; None when it isn't meaningful."""
    planned_days = round(planned_weeks) * DAYS_PER_WEEK
    elapsed_days = elapsed_seconds / 86400
    if planned_days <= 0 or elapsed_days <= 0:
        return None
    ratio = planned_days / elapsed_days
    return round_down(ratio) if ratio >= 1 else None


def commit_times(root: Path, ref: str) -> list[int]:
    out = run(["git", "log", ref, "--format=%ct"], cwd=root)
    return sorted(int(line) for line in out.split())


def history_numbers(timestamps: Iterable[int]) -> dict[str, Any]:
    times = sorted(timestamps)
    if not times:
        raise SystemExit("build-stats: no commits found on the ref")
    elapsed = times[-1] - times[0]
    return {
        "commits": len(times),
        "first_commit_at": iso(times[0]),
        "last_commit_at": iso(times[-1]),
        "elapsed_seconds": elapsed,
        "elapsed_hours": round(elapsed / 3600, 1),
        "elapsed_days": round(elapsed / 86400, 1),
    }


def plan_numbers(plan: dict[str, Any]) -> dict[str, Any]:
    """Counts and totals from docs/plan/dependencies.json. No story text leaves this function."""
    stories = plan["stories"]
    estimate_days = sum(float(s["estimate_days"]) for s in stories)
    critical_days = max((float(s.get("chain_after_days", 0)) for s in stories), default=0.0)
    epics: dict[str, bool] = {}
    for s in stories:
        epics[s["epic"]] = epics.get(s["epic"], True) and s["status"] == "done"
    return {
        "estimate_days": round(estimate_days, 1),
        "estimate_hours": round(estimate_days * HOURS_PER_DAY),
        "planned_weeks": round(critical_days / WORKDAYS_PER_WEEK, 1),
        "stories_total": len(stories),
        "stories_delivered": sum(s["status"] == "done" for s in stories),
        "epics_total": len(epics),
        "epics_delivered": sum(epics.values()),
    }


def security_fixed(review: str) -> int:
    """Findings whose final disposition starts with "Fixed" in the Final dispositions table."""
    section = review.split("## Final dispositions", 1)
    if len(section) < 2:
        return 0
    body = section[1].split("\n## ", 1)[0]
    fixed = 0
    for line in body.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2 or not re.fullmatch(r"[RF]-\d+", cells[0]):
            continue
        if cells[1].lstrip("*").startswith("Fixed"):
            fixed += 1
    return fixed


# --- Tests, by collection -------------------------------------------------------------------

Runner = Callable[[Sequence[str], Path, dict[str, str]], str]


def parse_pytest(output: str) -> int:
    match = re.search(r"(\d+)(?:/\d+)? tests? collected", output)
    if not match:
        raise ValueError("pytest --collect-only printed no 'N tests collected' line")
    return int(match.group(1))


def parse_vitest(listing: str) -> int:
    return len(json.loads(listing))


def parse_playwright(output: str) -> int:
    match = re.search(r"Total: (\d+) tests? in \d+ files?", output)
    if not match:
        raise ValueError("playwright test --list printed no 'Total: N tests' line")
    return int(match.group(1))


def parse_go(output: str) -> int:
    return sum(1 for line in output.splitlines() if re.fullmatch(r"Test\w*", line.strip()))


def collect_tests(root: Path, runner: Runner) -> list[dict[str, Any]]:
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    backend = parse_pytest(
        runner(["uv", "run", "--frozen", "pytest", "--collect-only", "-q"], root / "backend", env)
    )
    with tempfile.TemporaryDirectory(prefix="pc-build-stats-") as tmp:
        listing = Path(tmp) / "vitest.json"
        runner(
            ["pnpm", "exec", "vitest", "list", "--staticParse=false", f"--json={listing}"],
            root / "frontend",
            env,
        )
        frontend = parse_vitest(listing.read_text(encoding="utf-8"))
    # A base URL stops the Playwright config from preparing a server it won't need to list.
    pw_env = {**env, "PC_E2E_BASE_URL": "http://127.0.0.1:9"}
    browser = parse_playwright(
        runner(["pnpm", "exec", "playwright", "test", "--list"], root / "frontend", pw_env)
    )
    cli = parse_go(runner(["go", "test", "-list", ".", "./..."], root / "cli", env))
    return [
        {"id": "backend", "name": "Backend", "tool": "pytest", "count": backend},
        {"id": "frontend", "name": "Web app", "tool": "Vitest", "count": frontend},
        {
            "id": "browser",
            "name": "Browser, desktop and phone",
            "tool": "Playwright",
            "count": browser,
        },
        {"id": "cli", "name": "Creator CLI", "tool": "go test", "count": cli},
    ]


def subprocess_runner(cmd: Sequence[str], cwd: Path, env: dict[str, str]) -> str:
    result = subprocess.run(  # noqa: S603 - fixed commands, no shell
        list(cmd), cwd=cwd, env=env, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        sys.stderr.write(result.stdout[-2000:] + result.stderr[-2000:])
        raise SystemExit(f"build-stats: `{' '.join(cmd)}` failed in {cwd.name}/")
    return result.stdout + result.stderr


# --- Output ---------------------------------------------------------------------------------

ALLOWED_KEYS = frozenset(
    {
        "generated_at",
        "commit",
        "code",
        "languages",
        "name",
        "product",
        "test",
        "product_lines",
        "test_lines",
        "total_lines",
        "test_files",
        "tests",
        "suites",
        "id",
        "tool",
        "count",
        "total",
        "effort",
        "estimate_days",
        "estimate_hours",
        "planned_weeks",
        "first_commit_at",
        "last_commit_at",
        "elapsed_hours",
        "elapsed_days",
        "planned_calendar_days",
        "calendar_speedup",
        "delivery",
        "commits",
        "stories_total",
        "stories_delivered",
        "epics_total",
        "epics_delivered",
        "languages_used",
        "security_findings_fixed",
    }
)
SAFE_STRING = re.compile(r"[A-Za-z0-9 .,:+()\-]{0,40}")


def assert_public(data: Any, where: str = "$") -> None:
    """Refuse anything that isn't a plain number or a short label.

    Keys must be on the allowlist and strings short, with no slash, backslash or "@": so no
    paths, URLs, emails, machine names or sentences from the docs can slip into the page.
    """
    if isinstance(data, dict):
        for key, value in data.items():
            if key not in ALLOWED_KEYS:
                raise ValueError(f"build-stats: key {where}.{key} is not on the public allowlist")
            assert_public(value, f"{where}.{key}")
    elif isinstance(data, list):
        for i, value in enumerate(data):
            assert_public(value, f"{where}[{i}]")
    elif isinstance(data, str):
        if not SAFE_STRING.fullmatch(data):
            raise ValueError(f"build-stats: {where} is not a short plain label")
    elif not (data is None or isinstance(data, bool | int | float)):
        raise ValueError(f"build-stats: {where} has an unexpected type")


def iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def run(cmd: Sequence[str], cwd: Path) -> str:
    return subprocess.run(  # noqa: S603 - fixed git commands, no shell
        list(cmd), cwd=cwd, capture_output=True, text=True, check=True
    ).stdout


def build(root: Path, ref: str, runner: Runner) -> dict[str, Any]:
    code = scan_code(root, tracked_files(root))
    history = history_numbers(commit_times(root, ref))
    plan = plan_numbers(
        json.loads((root / "docs/plan/dependencies.json").read_text(encoding="utf-8"))
    )
    review = root / "docs/security/pre-pilot-review.md"
    fixed = security_fixed(review.read_text(encoding="utf-8")) if review.is_file() else 0
    suites = collect_tests(root, runner)
    test_files = code.pop("test_files")
    data = {
        "generated_at": iso(int(datetime.now(UTC).timestamp())),
        "commit": run(["git", "rev-parse", "--short", "HEAD"], cwd=root).strip(),
        "code": code,
        "tests": {
            "suites": suites,
            "total": sum(s["count"] for s in suites),
            "test_files": test_files,
        },
        "effort": {
            "estimate_days": plan["estimate_days"],
            "estimate_hours": plan["estimate_hours"],
            "planned_weeks": plan["planned_weeks"],
            "planned_calendar_days": round(plan["planned_weeks"]) * DAYS_PER_WEEK,
            "first_commit_at": history["first_commit_at"],
            "last_commit_at": history["last_commit_at"],
            "elapsed_hours": history["elapsed_hours"],
            "elapsed_days": history["elapsed_days"],
            "calendar_speedup": calendar_speedup(plan["planned_weeks"], history["elapsed_seconds"]),
        },
        "delivery": {
            "commits": history["commits"],
            "stories_delivered": plan["stories_delivered"],
            "stories_total": plan["stories_total"],
            "epics_delivered": plan["epics_delivered"],
            "epics_total": plan["epics_total"],
            "languages_used": len(code["languages"]),
            "security_findings_fixed": fixed,
        },
    }
    assert_public(data)
    return data


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--ref", default="main", help="branch whose history is measured")
    parser.add_argument("--out", type=Path, default=OUT, help="JSON file to write")
    args = parser.parse_args(argv)
    data = build(REPO_ROOT, args.ref, subprocess_runner)
    out = args.out if args.out.is_absolute() else REPO_ROOT / args.out
    out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    code, effort = data["code"], data["effort"]
    print(
        f"build-stats: {code['total_lines']:,} lines of code ({code['test_lines']:,} test), "
        f"{data['tests']['total']:,} tests, {effort['elapsed_days']} days elapsed "
        f"vs ~{round(effort['planned_weeks'])} weeks planned -> {out.relative_to(REPO_ROOT)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
