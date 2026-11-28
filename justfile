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

# --- Quality ----------------------------------------------------------------------------

# Lint and type-check backend, frontend and CLI
lint:
    just backend::lint
    just frontend::lint
    just cli::lint

# Run every test suite: secret guards, dev-stack portability, migration heads, backend, frontend
# (Vitest, then Playwright + axe in Chromium), CLI
test: ensure-hooks
    just test-secret-guards
    just test-dev-stack
    just db-check-heads
    just backend::test
    just frontend::test
    just frontend::e2e
    just cli::test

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
