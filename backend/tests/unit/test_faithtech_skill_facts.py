"""Keeps the FaithTech skill true to the team repository template (E09.S2).

The skill (``skill/faithtech/``) tells Claude what to run and what each deploy message means.
Its E09.S2 dry runs found several places where that had drifted from ``templates/team-repo/``.
These checks fail when it drifts again:

* every link and ``#anchor`` in the skill's files resolves;
* every template path the files Claude reads name exists in the template;
* every message they quote from the template (or the team page, or Creator) is still its text;
* the platform facts they state (port, health check, what goes into the image, limits) match;
* the files Claude reads stay concise and in the voice guide's spelling, and never point Claude
  at the files written for people (the outline, the dry runs, the review pack);
* the dry runs, the protocol for real ones and the FaithTech review pack are there, and the
  outline says it is pending FaithTech's approval.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SKILL = REPO / "skill" / "faithtech"
TEMPLATE = REPO / "templates" / "team-repo"
# For the people who review the skill, not for Claude: listed once, in the file package.sh
# leaves them out of the plugin bundle with (tar -X).
NOT_FOR_CLAUDE = SKILL / ".not-for-claude"
FOR_PEOPLE = {
    line.strip().removeprefix("./")
    for line in NOT_FOR_CLAUDE.read_text(encoding="utf-8").splitlines()
    if line.strip()
}
FOR_CLAUDE = sorted(p for p in SKILL.glob("*.md") if p.name not in FOR_PEOPLE)
EVERY_DOC = sorted(SKILL.rglob("*.md"))
LINK = re.compile(r"\]\(([^)\s]+)\)")
CODE = re.compile(r"`([^`\n]+)`")
TEMPLATE_PATH = re.compile(
    r"^(?:(?:app|deploy|docs|migrations|db|tests|\.github)/[\w./-]*"
    r"|Dockerfile|docker-compose\.yml|requirements\.txt|\.gitignore|\.pre-commit-config\.yaml)$"
)
EXAMPLE_MIGRATION = re.compile(r"^migrations/(\d{3})_[a-z0-9_<>]+\.sql$")


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def skill_text() -> str:
    return "\n".join(read(p) for p in FOR_CLAUDE)


def flat(text: str) -> str:
    """Text with line breaks and runs of spaces as single spaces (quotes wrap in Markdown)."""
    return " ".join(text.split())


def slug(heading: str) -> str:
    """The anchor GitHub (and most Markdown viewers) give a heading."""
    text = re.sub(r"[`*_]", "", heading.strip().lower())
    text = re.sub(r"[^\w\s-]", "", text)
    return re.sub(r"\s", "-", text)


def anchors(path: Path) -> set[str]:
    return {slug(m) for m in re.findall(r"^#{1,6} (.+)$", read(path), re.MULTILINE)}


def test_the_skill_is_where_the_tests_expect() -> None:
    names = {p.name for p in FOR_CLAUDE}
    assert {"SKILL.md", "idea.md", "plan.md", "design.md", "build.md", "ship.md"} <= names
    assert {"environment.md", "troubleshooting.md"} <= names


@pytest.mark.parametrize("doc", EVERY_DOC, ids=lambda p: str(p.relative_to(SKILL)))
def test_every_link_and_anchor_resolves(doc: Path) -> None:
    for target in LINK.findall(read(doc)):
        if target.startswith(("http://", "https://", "mailto:")):
            continue
        file, _, anchor = target.partition("#")
        dest = (doc.parent / file).resolve() if file else doc
        assert dest.exists(), f"{doc.name}: {target} doesn't exist"
        if anchor:
            assert anchor in anchors(dest), f"{doc.name}: no heading for #{anchor} in {dest.name}"


@pytest.mark.parametrize("doc", FOR_CLAUDE, ids=lambda p: p.name)
def test_every_template_path_it_names_exists(doc: Path) -> None:
    for token in CODE.findall(read(doc)):
        if not TEMPLATE_PATH.match(token) or "NNN" in token:
            continue
        example = EXAMPLE_MIGRATION.match(token)
        if example and example.group(1) != "001":
            continue  # a new file the team would add, like migrations/002_add_requests.sql
        assert (TEMPLATE / token).exists(), f"{doc.name} names `{token}`, not in the template"


# (text the skill quotes, the file it comes from, relative to the repository)
QUOTED = [
    ("A password, token or key is in your code", "templates/team-repo/deploy/check-secrets.sh"),
    ("The secret check couldn't run", "templates/team-repo/deploy/check-secrets.sh"),
    (
        "A database migration failed, so the new version didn't start",
        "templates/team-repo/deploy/deploy.sh",
    ),
    ("Your app didn't start", "templates/team-repo/deploy/deploy.sh"),
    ("Nothing in that file ran", "templates/team-repo/deploy/migration-advice.sh"),
    ("That file already ran on your database", "templates/team-repo/deploy/migration-advice.sh"),
    ("missing the Actions secret PC_KUBECONFIG", "templates/team-repo/deploy/deploy.sh"),
    (
        "Your app is live, but it couldn't reach its database, so any new files in migrations/"
        " have not run yet",
        "templates/team-repo/deploy/deploy.sh",
    ),
    ("Your team page may not show this deploy", "templates/team-repo/deploy/report.sh"),
    ("Your app is live at https://", "templates/team-repo/.github/workflows/deploy.yml"),
    ("The database is unavailable right now.", "templates/team-repo/app/main.py"),
    ("was changed after it ran", "templates/team-repo/app/migrate.py"),
    ("the file is gone", "templates/team-repo/app/migrate.py"),
    ("read-only transaction", "templates/team-repo/README.md"),
    ("Changing the database: migrations", "templates/team-repo/README.md"),
    ("Try it on your laptop", "templates/team-repo/README.md"),
    ("Size limit", "templates/team-repo/README.md"),
    ("Deploying…", "frontend/src/features/team-page/sections/deployments.tsx"),
    ("See what happened", "frontend/src/features/team-page/sections/deployments.tsx"),
    ("your latest change is going live", "cli/internal/launch/format.go"),
    ("They have never built software before", "cli/internal/launch/hooks.go"),
]


@pytest.mark.parametrize(("text", "source"), QUOTED, ids=[q[0][:40] for q in QUOTED])
def test_every_message_it_quotes_is_still_the_real_text(text: str, source: str) -> None:
    assert text in flat(skill_text()), f"the skill no longer quotes {text!r}: drop it from QUOTED"
    assert text in flat(read(REPO / source)), f"{source} no longer says {text!r}: fix the skill"


def test_the_people_only_files_are_one_list_that_package_sh_uses() -> None:
    assert {".not-for-claude", "OUTLINE.md", "REVIEW-REQUEST.md", "dry-runs"} <= FOR_PEOPLE
    for name in FOR_PEOPLE:
        assert (SKILL / name).exists(), name
    assert "tar -cf - -X .not-for-claude ." in read(REPO / "creator-plugin" / "package.sh")


def test_the_templates_claude_md_gives_claude_the_same_rules() -> None:
    """The team repository's CLAUDE.md is read every session, skill or not (F04, F09, item 4
    of the E09.S2 review): it must not contradict the skill."""
    claude = flat(read(TEMPLATE / "CLAUDE.md"))
    assert "never edit or rename a migration that has run live: add a new one" in claude
    assert "A file whose migration failed in a deploy never ran live: fix that file" in claude
    assert "has been pushed" not in claude
    assert "use `docker compose up --build -d` (or ask the builder to run it in another" in claude
    assert "in the foreground it never returns and blocks the session" in claude
    assert "needs its own explicit yes from the team" in claude
    skill = flat(skill_text())
    assert "Never edit or rename a migration that has run live." in skill
    assert "A file whose *migration* failed" in skill
    assert "has been pushed" not in skill


def test_the_deploy_closing_lines_and_migration_hints_are_the_ones_it_explains() -> None:
    advice = read(TEMPLATE / "deploy" / "migration-advice.sh")
    migrate = read(TEMPLATE / "app" / "migrate.py")
    deploy = read(TEMPLATE / "deploy" / "deploy.sh")
    assert '"$logs" | deploy/migration-advice.sh' in deploy
    assert "or add a new one" not in deploy + advice
    # Each case the advice keys on is still migrate.py's own words.
    for said in ("failed, so nothing in it was kept", "was changed after it ran", "file is gone"):
        assert said in advice, said
        assert said in migrate, said
    # The hints the skill relies on (F12, the NOT NULL case on a table with rows).
    assert "NOT NULL DEFAULT" in migrate
    assert "don't add a new one" in migrate
    assert "NOT NULL" in skill_text()
    assert "DEFAULT" in skill_text()


def test_the_platform_facts_it_states_match_the_template() -> None:
    skill = skill_text()
    main = read(TEMPLATE / "app" / "main.py")
    compose = read(TEMPLATE / "docker-compose.yml")
    dockerfile = read(TEMPLATE / "Dockerfile")
    k8s = read(TEMPLATE / "deploy" / "k8s" / "app.yaml")
    migrate = read(TEMPLATE / "app" / "migrate.py")
    deploy = read(TEMPLATE / "deploy" / "deploy.sh")

    # Port 8080 and GET /healthz, on the laptop and live.
    assert 'os.environ.get("PORT", "8080")' in main
    assert '"/healthz"' in main
    assert "containerPort: 8080" in k8s
    assert "path: /healthz" in k8s
    assert "port **8080**" in skill
    assert "`GET /healthz` answers 200" in skill
    # The laptop app: started in the background, ports changed with APP_PORT / DB_PORT.
    assert "${APP_PORT:-8080}" in compose
    assert "${DB_PORT:-5432}" in compose
    assert "docker compose up --build -d" in skill
    assert "APP_PORT=8081 DB_PORT=5434 docker compose up --build -d" in skill
    # Only app/, migrations/ and requirements.txt go into the image (so tests/ doesn't), and
    # it starts with python -m app.main.
    copied = {line.split()[1] for line in dockerfile.splitlines() if line.startswith("COPY ")}
    assert copied == {"requirements.txt", "app", "migrations"}, copied
    assert "only `app/`, `migrations/` and `requirements.txt` go" in skill
    assert "they aren't in the app's image" in skill
    assert 'CMD ["python", "-m", "app.main"]' in dockerfile
    assert "`python -m app.main`" in skill
    # The page is a string.Template baked into the image: $ is special, changes need a rebuild.
    assert 'Template((Path(__file__).parent / "page.html")' in main
    assert "COPY app ./app" in dockerfile
    assert "`$$`" in skill
    # The laptop database for psql.
    init = read(TEMPLATE / "db" / "local-init.sql")
    assert "CREATE ROLE app" in init
    assert "CREATE DATABASE app" in init
    assert 'docker compose exec db psql -U app app -c "SELECT * FROM visits"' in skill
    assert "CREATE TABLE IF NOT EXISTS visits" in read(
        TEMPLATE / "migrations" / "001_create_visits.sql"
    )
    # Migrations: transaction words refused, 2 minutes per statement, 5 minutes to start.
    for word in ("BEGIN", "COMMIT", "END", "ROLLBACK"):
        assert f'"{word}"' in migrate
        assert f"`{word}`" in skill
    assert '"MIGRATE_STATEMENT_TIMEOUT", "2min"' in migrate
    assert "2 minutes" in skill
    assert "deadline=$((SECONDS + 300))" in deploy
    assert "up to 5 minutes" in skill
    # Limits.
    assert "limits: { cpu: 500m, memory: 256Mi }" in k8s
    assert "256 MiB" in skill
    assert "`500m`" in skill


def test_what_claude_reads_stays_concise_and_in_the_voice() -> None:
    lines = {p.name: len(read(p).splitlines()) for p in FOR_CLAUDE}
    # SKILL.md loads up front; topic files load stage by stage (progressive disclosure).
    assert lines["SKILL.md"] <= 120, lines
    assert all(n <= 170 for n in lines.values()), lines
    assert sum(lines.values()) <= 720, lines
    text = skill_text()
    # US spelling, like the product's copy (voice-and-copy.md, "Mechanics").
    assert not re.search(r"\b(colour|organis|behaviour|favourite|centre|licence)", text, re.I)
    # No emoji, and no exclamation marks to copy.
    assert not re.search("[\U0001f000-\U0001faff☀-➿]", text)
    assert "!" not in re.sub(r"`[^`]*`", "", text)
    # Claude never gets pointed at the files written for people.
    for doc in FOR_CLAUDE:
        for target in LINK.findall(read(doc)):
            assert not target.startswith(("dry-runs", "OUTLINE", "REVIEW-REQUEST")), doc.name


def test_dry_runs_protocol_and_review_pack_are_ready() -> None:
    runs = SKILL / "dry-runs"
    changelog = read(runs / "README.md")
    walks = read(runs / "01-new-builder-maya.md") + read(runs / "02-experienced-builder-daniel.md")
    assert changelog.index("## CHANGELOG") < changelog.index("## Method")
    ids = re.findall(r"^\| (F\d\d) \|", changelog, re.MULTILINE)
    assert ids, changelog
    assert len(ids) == len(set(ids)), ids
    for finding in ids:
        assert finding in walks, f"{finding} is in the CHANGELOG but in neither walkthrough"
    for moment in ("Failure A: a failed deploy", "Failure B: a failed migration", "I'm stuck"):
        assert walks.count(f"### {moment}") + walks.count(f'### "{moment}') == 2, moment
    protocol = read(runs / "PROTOCOL.md")
    for part in ("## Who", "## Consent and recording", "## What to observe", "## What to measure"):
        assert part in protocol, part
    review = read(SKILL / "REVIEW-REQUEST.md")
    for part in ("## 1. The purpose framing", "## 2. Tone", "## 4. Anything you'd never want"):
        assert part in review, part
    assert "Sign-off checklist" in review
    assert "**Status: pending FaithTech approval.**" in read(SKILL / "OUTLINE.md")
