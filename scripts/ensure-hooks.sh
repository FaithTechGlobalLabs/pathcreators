#!/usr/bin/env bash
# Makes sure this clone runs the gitleaks pre-commit hook (.githooks/pre-commit).
#
#   scripts/ensure-hooks.sh           install it if no hooks path is set, else warn loudly
#   scripts/ensure-hooks.sh --check   only report; exit 1 if it is not active
#
# Run by `just up` and `just test`, so nobody has to remember `just install-hooks`. It never
# replaces a hooks path someone set on purpose (husky, a global hooks folder, ...).
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/.." && pwd)
mode=${1:-install}

warn() { printf '\n  WARNING: %s\n\n' "$*" >&2; }

if ! git -C "$repo_root" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  warn "$repo_root is not a git checkout, so the gitleaks pre-commit hook cannot be installed."
  exit 0
fi

# Resolves a hooks path the way git does (relative paths are relative to the work tree).
resolve() {
  case "$1" in
    "") return 0 ;;
    /*) (cd "$1" 2>/dev/null && pwd -P) || true ;;
    *) (cd "$repo_root/$1" 2>/dev/null && pwd -P) || true ;;
  esac
}

want=$(resolve .githooks)
current=$(git -C "$repo_root" config --get core.hooksPath || true)

if [ -n "$current" ] && [ "$(resolve "$current")" = "$want" ]; then
  if [ ! -x "$repo_root/.githooks/pre-commit" ]; then
    warn ".githooks/pre-commit is not executable, so git skips it. Run: chmod +x .githooks/pre-commit"
    exit 1
  fi
  command -v gitleaks >/dev/null 2>&1 || warn "gitleaks is not installed; the pre-commit hook will refuse commits until it is (https://github.com/gitleaks/gitleaks#installing)."
  exit 0
fi

if [ "$mode" = "--check" ]; then
  warn "the gitleaks pre-commit hook is NOT active in this clone (core.hooksPath=${current:-unset}). Run: just install-hooks"
  exit 1
fi

if [ -n "$current" ]; then
  warn "core.hooksPath is set to '$current', so the gitleaks pre-commit hook (.githooks/pre-commit) does NOT run. If that is not deliberate, run: just install-hooks"
  exit 0
fi

git -C "$repo_root" config core.hooksPath .githooks
echo "==> Installed the gitleaks pre-commit hook for this clone (core.hooksPath=.githooks)."
command -v gitleaks >/dev/null 2>&1 || warn "gitleaks is not installed; the pre-commit hook will refuse commits until it is (https://github.com/gitleaks/gitleaks#installing)."
exit 0
