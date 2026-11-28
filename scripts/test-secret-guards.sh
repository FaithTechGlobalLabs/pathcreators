#!/usr/bin/env bash
# Proves the secret guards work, without ever planting a secret in this repository:
#   0. This clone has the gitleaks pre-commit hook active (a warning outside a git checkout).
#   1. .gitignore ignores .secrets/, .env files, keys and kubeconfigs.
#   2. In a throwaway git repo that uses our .githooks and .gitleaks.toml, a commit with a
#      freshly generated fake secret is BLOCKED, a forced .secrets/ file is BLOCKED, and a
#      clean commit passes.
# Run with `just test-secret-guards` (part of `just test`).
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/.." && pwd)
fail=0
pass() { printf '  ok    %s\n' "$1"; }
bad() { printf '  FAIL  %s\n' "$1"; fail=1; }

echo "Secret guards"

# --- 0. this clone's pre-commit hook ---------------------------------------------
if ! git -C "$repo_root" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  printf '  warn  %s is not a git checkout, so no pre-commit hook can be checked\n' "$repo_root"
elif "$repo_root/scripts/ensure-hooks.sh" --check 2>/dev/null; then
  pass "this clone runs .githooks/pre-commit (core.hooksPath)"
else
  bad "this clone does NOT run the gitleaks pre-commit hook; run: just install-hooks"
fi

# Scratch repo with our .gitignore, hooks and gitleaks config (works outside a checkout too).
command -v gitleaks >/dev/null || { echo "gitleaks is not installed" >&2; exit 1; }

scratch=$(mktemp -d "${TMPDIR:-/tmp}/pc-secret-guards.XXXXXX")
trap 'rm -rf "$scratch"' EXIT
cp "$repo_root/.gitleaks.toml" "$scratch/"
cp -r "$repo_root/.githooks" "$scratch/"
cp "$repo_root/.gitignore" "$scratch/"
git -C "$scratch" init -q -b main
git -C "$scratch" config user.email "guard-test@example.invalid"
git -C "$scratch" config user.name "guard test"
git -C "$scratch" config commit.gpgsign false
git -C "$scratch" config core.hooksPath .githooks

# --- 1. .gitignore ------------------------------------------------------------
for path in .secrets/database_url .secrets/anything .env .env.local backend/.env id.pem tls.key kubeconfig terraform.tfstate; do
  if git -C "$scratch" check-ignore -q --no-index "$path"; then
    pass ".gitignore ignores $path"
  else
    bad ".gitignore does not ignore $path"
  fi
done
for path in .env.example config/secrets.manifest.yaml; do
  if git -C "$scratch" check-ignore -q --no-index "$path"; then
    bad ".gitignore wrongly ignores $path"
  else
    pass ".gitignore keeps $path committable"
  fi
done

# --- 2. pre-commit hook + gitleaks in the scratch repo --------------------------
commit() { git -C "$scratch" commit -q -m "$1" >"$scratch/.out" 2>&1; }
# Random alphanumeric string of length $1 (pipefail off: head closes the pipe early on purpose).
randstr() { (set +o pipefail; LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c "$1"); }

git -C "$scratch" add .gitleaks.toml .githooks .gitignore
if commit "clean commit"; then pass "clean commit is allowed"; else bad "clean commit was blocked"; cat "$scratch/.out"; fi

# A fake GitHub token, generated now so it never exists in this repository's files.
rand=$(randstr 36)
printf 'GITHUB_TOKEN = "ghp_%s"\n' "$rand" >"$scratch/settings.py"
git -C "$scratch" add settings.py
if commit "plant a fake token"; then
  bad "gitleaks did NOT block a fake GitHub token"
else
  pass "gitleaks blocks a fake GitHub token"
fi
git -C "$scratch" rm -q --cached settings.py && rm "$scratch/settings.py"

# A database URL with an inline password (our custom rule).
pw=$(randstr 20)
printf 'url = "postgresql+asyncpg://app:%s@db.internal:5432/app"\n' "$pw" >"$scratch/db.py"
git -C "$scratch" add db.py
if commit "plant a dsn"; then
  bad "gitleaks did NOT block a database URL with a password"
else
  pass "gitleaks blocks a database URL with an inline password"
fi
git -C "$scratch" rm -q --cached db.py && rm "$scratch/db.py"

# Redis's password-only form, with an empty user name.
pw=$(randstr 20)
printf 'REDIS_URL = "redis://:%s@cache.internal:6379/0"\n' "$pw" >"$scratch/cache.py"
git -C "$scratch" add cache.py
if commit "plant a redis url"; then
  bad "gitleaks did NOT block a redis://:<password>@host URL"
else
  pass "gitleaks blocks a redis://:<password>@host URL"
fi
git -C "$scratch" rm -q --cached cache.py && rm "$scratch/cache.py"

# A URL without a password is fine.
printf 'REDIS_URL = "redis://127.0.0.1:58379/0"\n' >"$scratch/cache_ok.py"
git -C "$scratch" add cache_ok.py
if commit "redis url without password"; then pass "redis URL without a password is allowed"; else bad "redis URL without a password was blocked"; cat "$scratch/.out"; fi

# A placeholder DSN is fine.
printf 'url = "postgresql+asyncpg://app:<password>@db.internal:5432/app"\n' >"$scratch/example.py"
git -C "$scratch" add example.py
if commit "placeholder dsn"; then pass "placeholder DSN is allowed"; else bad "placeholder DSN was blocked"; cat "$scratch/.out"; fi

# Force-adding a file from .secrets/ is refused even if gitleaks would not flag it.
mkdir -p "$scratch/.secrets" && printf 'not-a-real-value\n' >"$scratch/.secrets/session_secret"
git -C "$scratch" add -f .secrets/session_secret
if commit "force-add a secret file"; then
  bad "a forced .secrets/ file was committed"
else
  pass "forced .secrets/ files are refused"
fi

if [ "$fail" -ne 0 ]; then
  echo "Secret guards: FAILED" >&2
  exit 1
fi
echo "Secret guards: all passed"
