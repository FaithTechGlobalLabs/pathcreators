# PathCreators task runner. Run `just` to list recipes.
# Local setup: docs/engineering/local-development.md

set shell := ["bash", "-euo", "pipefail", "-c"]

mod backend
mod frontend
mod cli

# List recipes
default:
    @just --list --list-submodules

# --- Local stack ----------------------------------------------------------------------

# Start Postgres, Redis, Mailpit, the API and the web app (http://127.0.0.1:58173)
up: ensure-hooks
    ./scripts/dev-stack.sh up

# Stop the API, the web app and the compose services (keeps the database volume)
down:
    ./scripts/dev-stack.sh down

# Stop everything and wipe the local database volume
reset:
    ./scripts/dev-stack.sh reset

# Show what is running and the API health
status:
    ./scripts/dev-stack.sh status

# Follow the API and web logs (or one of them: just logs api)
logs which="":
    ./scripts/dev-stack.sh logs {{ which }}

# Create the local k3d cluster pc-dev (API on 127.0.0.1:58443, kubeconfig in .run/)
k3d-up:
    ./scripts/k3d.sh up

# Delete the local k3d cluster
k3d-down:
    ./scripts/k3d.sh down

# --- Local staging: k3d stand-in for DigitalOcean staging (docs/engineering/local-staging.md)

# Create the local staging cluster + registry and apply infra/terraform/envs/local
local-staging-up:
    ./scripts/local-staging.sh up

# Pause the local staging cluster (keeps its data)
local-staging-stop:
    ./scripts/local-staging.sh stop

# Resume a paused local staging cluster
local-staging-start:
    ./scripts/local-staging.sh start

# Delete the local staging cluster and its registry (wipes its data)
local-staging-down:
    ./scripts/local-staging.sh down

# Show nodes, platform pods and the URL of local staging
local-staging-status:
    ./scripts/local-staging.sh status

# Build, push to the k3d registry, migrate and roll out, then smoke-test (local CD)
deploy-local-staging *args:
    ./scripts/deploy-local-staging.sh {{ args }}

# Observability demo on local staging: errors reach the Sentry stand-in, killing the API or a
# gateway pod fires alerts at the webhook receiver (errors|alerts|gateway|all)
observability-demo *args:
    ./scripts/observability-demo.sh {{ args }}

# Back up the local staging platform DB to .run/backups/
db-backup:
    KUBECONFIG="$(./scripts/local-staging.sh kubeconfig)" ./scripts/db-backup.sh backup

# Prove a platform DB backup restores data written before it (pass --in-place to restore over it)
db-restore-drill *args:
    ./scripts/db-restore-drill.sh {{ args }}

# Regenerate the typed API client from the backend's OpenAPI document
api-client:
    ./scripts/api-client.sh generate

# Fail if the generated API client is stale (CI contract check)
api-client-check:
    ./scripts/api-client.sh check

# --- Creator release (cli/release/README.md) -------------------------------------------

# The release workflow's steps locally with a generated key; nothing is published (--test-sign-windows)
release-dry-run *args:
    ./cli/release/dry-run.sh {{ args }}

# Run the installers in Ubuntu/Debian/Alpine containers and check install.ps1 for PowerShell 5.1
release-device-matrix *args:
    ./cli/release/device-matrix.sh {{ args }}

# Creator + the FaithTech plugin against the installed Claude Code (the weekly compat check)
compat-smoke:
    ./cli/release/compat-smoke.sh

# --- User guide (docs/guide/README.md) ---------------------------------------------------

# Build the user guide into a static site at docs/guide/_site/ (open docs/guide/_site/index.html)
guide *args:
    python3 docs/guide/tools/build_site.py {{ args }}

# --- Quality ----------------------------------------------------------------------------

# Lint and type-check backend, frontend and CLI
lint:
    just backend::lint
    just frontend::lint
    just cli::lint

# Run every test suite: secret guards, dev-stack portability, deploy tooling, migration heads,
# backend, frontend (Vitest, then Playwright + axe in Chromium), CLI
test: ensure-hooks
    just test-secret-guards
    just test-dev-stack
    just test-scripts
    just db-check-heads
    just backend::test
    just frontend::test
    just frontend::e2e
    just cli::test

# Isolation suite (E14.S1): cross-namespace, -DB, -repo, -team token; needs pc-e01s2 unless --no-cluster
isolation *args:
    ./scripts/isolation/run.sh {{ args }}

# Format backend, frontend and CLI code
fmt:
    just backend::fmt
    just frontend::fmt
    just cli::fmt

# Check scripts/*.sh stay portable (macOS bash 3.2 + BSD tools) and start/stop works
test-dev-stack:
    ./scripts/test-dev-stack.sh

# Fail if the Alembic migration history has more than one head
db-check-heads:
    just backend::check-heads

# --- Secrets (implementation-plan §6) ---------------------------------------------------

# Check .secrets/ against config/secrets.manifest.yaml (names only, never values)
check-secrets env="local":
    cd backend && uv run --frozen python -m pathcreators.devtools.secrets --dir ../.secrets check --env {{ env }}

# Create dev-only values for local secrets that are missing (never overwrites, never prints)
init-secrets:
    cd backend && uv run --frozen python -m pathcreators.devtools.secrets --dir ../.secrets init

# Install the git hooks (gitleaks pre-commit) for this clone
install-hooks:
    git config core.hooksPath .githooks
    @echo "Hooks installed: gitleaks now scans every commit."

# Install the gitleaks hook if no hooks path is set, or warn loudly (run by up and test)
ensure-hooks:
    @./scripts/ensure-hooks.sh

# Scan the history of the current branch for secrets (pass --log-opts=--all for every ref)
scan-secrets *args="--log-opts=HEAD":
    gitleaks git --redact --no-banner --config .gitleaks.toml {{ args }} .

# Prove .gitignore + gitleaks + the pre-commit hook block secrets (uses a throwaway repo)
test-secret-guards:
    ./scripts/test-secret-guards.sh

# --- CI: the same steps as .github/workflows/ci.yml (one job per recipe) -------------------

# Run every CI job locally, exactly as GitHub Actions does
ci: ci-plan ci-secrets ci-backend ci-frontend ci-cli ci-scripts ci-infra

# Plan checks: dependency graph, zones and the progress table
ci-plan:
    python3 docs/plan/tools/dag.py check
    python3 docs/plan/tools/update_progress.py --check

# gitleaks over every commit of the current branch
ci-secrets:
    gitleaks git --redact --no-banner --config .gitleaks.toml .

# Backend: ruff + mypy, one Alembic head, pytest, pip-audit
ci-backend:
    just backend::lint
    just db-check-heads
    just backend::test
    just backend::audit

# Frontend: ESLint + Prettier + tsc, Vitest, Playwright + axe, production build, API contract, pnpm audit
ci-frontend:
    just frontend::lint
    just frontend::test
    just frontend::e2e
    just frontend::build
    just api-client-check
    just frontend::audit

# CLI: gofmt + go vet + staticcheck, go test, govulncheck
ci-cli:
    just cli::lint
    just cli::test
    just cli::audit

# Scripts: secret guards, portability, and tests for the deploy tooling
ci-scripts:
    just test-secret-guards
    just test-dev-stack
    just test-scripts

# Infrastructure: actionlint, Terraform (fmt, validate, mocked tests, tflint), Helm, alert rules + dashboards
ci-infra:
    actionlint
    ./scripts/ci/terraform-check.sh
    ./scripts/ci/helm-check.sh
    ./infra/helm/pathcreators/tests/check-observability.sh

# Isolation suite against the staging stand-in (.github/workflows/isolation.yml; needs the cluster, so not in `just ci`)
ci-isolation:
    ./scripts/isolation/run.sh

# Numbers for the public "Built with AI" page: code lines, collected tests, plan vs git history
# (writes frontend/src/features/build-story/build-stats.json; rules in scripts/build_stats.py)
build-stats:
    python3 scripts/build_stats.py

# Tests for the deploy, secrets and CI tooling in scripts/ (pytest + ruff)
test-scripts:
    cd backend && uv run --frozen ruff check ../scripts
    cd backend && uv run --frozen ruff format --check ../scripts
    cd backend && uv run --frozen pytest -c ../scripts/tests/pytest.ini ../scripts/tests
