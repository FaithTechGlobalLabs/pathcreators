#!/usr/bin/env bash
# E06.S1 demo, scripted on one Linux machine against the local stack:
#
#   1. install Creator with the sh one-liner from the local download endpoint into a temp dir
#   2. run `creator login` against the local stack
#   3. approve it in the browser (Playwright: sign in with the emailed code, tick, Approve)
#   4. `creator whoami` shows the team
#
#   cli/release/demo.sh            # needs Docker, uv, pnpm, Go, GoReleaser, curl, Chromium for
#                                  # Playwright (just frontend::setup-e2e)
#   PC_DEMO_KEEP=1 cli/release/demo.sh   # leave the stack running afterwards
#
# It uses its own compose project and ports (59340-59345), builds a signed release with a
# development key, and tears everything down at the end (`just reset` for this project only).
# The token is saved with the documented file fallback (CREATOR_CREDENTIAL_STORE=file), so the
# demo never writes to this machine's real keyring; the keychain path is covered by go tests.
set -euo pipefail

repo=$(cd "$(dirname "$0")/../.." && pwd)
cd "$repo"
export COMPOSE_PROJECT_NAME=pc-e06s1
export PC_POSTGRES_PORT=59340 PC_REDIS_PORT=59341 PC_MAILPIT_SMTP_PORT=59342
export PC_MAILPIT_UI_PORT=59343 PC_API_PORT=59344 PC_WEB_PORT=59345
web="http://127.0.0.1:$PC_WEB_PORT"
mailpit="http://127.0.0.1:$PC_MAILPIT_UI_PORT"
run_dir="$repo/.run/e06s1-demo"
rm -rf "$run_dir"
mkdir -p "$run_dir"
demo_home=$(mktemp -d "${TMPDIR:-/tmp}/pc-e06s1-demo.XXXXXX")
login_pid=""

cleanup() {
  [ -n "$login_pid" ] && kill "$login_pid" 2>/dev/null || true
  rm -rf "$demo_home"
  if [ -z "${PC_DEMO_KEEP:-}" ]; then
    just reset >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

step() { printf '\n=== %s\n' "$*"; }

step "Build a signed Creator release (GoReleaser snapshot, development RSA key)"
CREATOR_RELEASE_SKIP_TESTS=1 CREATOR_DEFAULT_SERVER="$web" cli/release/build-local.sh "$run_dir/release" | tee "$run_dir/build.log" | tail -n 4
export PATHCREATORS_CREATOR_RELEASE_DIR="$run_dir/release"
PATHCREATORS_CREATOR_SIGNING_PUBLIC_KEY=$(sed -n 's/^  export PATHCREATORS_CREATOR_SIGNING_PUBLIC_KEY=//p' "$run_dir/build.log")
export PATHCREATORS_CREATOR_SIGNING_PUBLIC_KEY

step "Start the local stack ($COMPOSE_PROJECT_NAME on ports 59340-59345)"
just up

step "Seed an event with an approved team: Lena leads, Daniel builds"
run_id=$(date +%s)
builder="daniel.builder+$run_id@example.org"
team_id=$(cd backend && PC_DEMO_LEADER="lena.leader+$run_id@example.org" PC_DEMO_BUILDER="$builder" \
  uv run --frozen --quiet python - <<'PY'
import asyncio, os, uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain.users.identity import EMAIL_ISSUER, VerifiedIdentity
from pathcreators.domain.users.service import get_or_create_user


async def main() -> None:
    database = Database.from_settings(DatabaseSettings())
    assert database is not None
    async with database.session() as db:
        people = {}
        for key in ("PC_DEMO_LEADER", "PC_DEMO_BUILDER"):
            email = os.environ[key]
            people[key] = await get_or_create_user(db, VerifiedIdentity(EMAIL_ISSUER, email, email, True))
        await db.flush()
        event_id, team_id = uuid.uuid4(), uuid.uuid4()
        now = datetime.now(UTC).replace(microsecond=0)
        await db.execute(
            text(
                "INSERT INTO events (id, name, timezone, starts_at, ends_at, build_starts_at,"
                " window_opens_at, window_closes_at, max_teams, max_team_size, quota_ai_tokens,"
                " quota_ai_requests, quota_design_requests, spend_cap_usd) VALUES (:id,"
                " 'Build Night Beirut', 'Asia/Beirut', :s, :e, :b, :s, :wc, 10, 6, 2000000, 2000,"
                " 200, 50)"
            ),
            {"id": event_id, "s": now - timedelta(hours=1), "e": now + timedelta(hours=5),
             "b": now - timedelta(minutes=30), "wc": now + timedelta(hours=4)},
        )
        leader, builder = people["PC_DEMO_LEADER"].id, people["PC_DEMO_BUILDER"].id
        await db.execute(
            text(
                "INSERT INTO teams (id, event_id, name, leader_user_id, status, decided_at)"
                " VALUES (:t, :e, 'Lamplight', :l, 'approved', now())"
            ),
            {"t": team_id, "e": event_id, "l": leader},
        )
        for user_id, role, is_builder in ((leader, "leader", False), (builder, "member", True)):
            await db.execute(
                text(
                    "INSERT INTO memberships (id, team_id, event_id, user_id, role, is_builder)"
                    " VALUES (gen_random_uuid(), :t, :e, :u, :r, :b)"
                ),
                {"t": team_id, "e": event_id, "u": user_id, "r": role, "b": is_builder},
            )
        await db.commit()
    await database.dispose()
    print(team_id)


asyncio.run(main())
PY
)
echo "Team Lamplight: $team_id; builder $builder"

step "1. Install Creator with the one-liner (into a temp dir)"
echo "\$ curl -fsSL $web/api/creator/install.sh | sh"
curl -fsSL "$web/api/creator/install.sh" |
  env HOME="$demo_home" XDG_CONFIG_HOME="$demo_home/.config" CREATOR_INSTALL_DIR="$demo_home/bin" PATHCREATORS_NO_LOGIN=1 sh
creator() { env HOME="$demo_home" XDG_CONFIG_HOME="$demo_home/.config" CREATOR_CREDENTIAL_STORE=file \
  CREATOR_NO_BROWSER=1 "$demo_home/bin/creator" "$@"; }
creator version

step "2. creator login"
creator login >"$run_dir/login.log" 2>&1 &
login_pid=$!
code=""
for _ in $(seq 1 50); do
  code=$(grep -Eo '[B-Z]{4}-[B-Z]{4}' "$run_dir/login.log" | head -n 1 || true)
  [ -n "$code" ] && break
  sleep 0.2
done
cat "$run_dir/login.log"
[ -n "$code" ] || { echo "creator login printed no code" >&2; exit 1; }

step "3. Approve in the browser (Playwright, desktop Chromium)"
PC_E2E_BASE_URL="$web" PC_E2E_MAILPIT_URL="$mailpit" PC_DEMO_BUILDER="$builder" \
  PC_DEMO_TEAM_ID="$team_id" PC_DEMO_DEVICE_CODE="$code" PC_DEMO_SCREENSHOTS="$run_dir/screenshots" \
  CI=1 just frontend::e2e e2e/creator-demo.spec.ts --project=desktop

if ! wait "$login_pid"; then
  login_pid=""
  cat "$run_dir/login.log"
  echo "creator login failed" >&2
  exit 1
fi
login_pid=""
sed -n '/Signed in as/,$p' "$run_dir/login.log"

step "4. creator whoami"
creator whoami
token=$(creator token)
case $token in
  pcb_*) echo "creator token: prints a builder token for Claude Code (pcb_…, not shown here)" ;;
  *) echo "creator token printed something unexpected" >&2; exit 1 ;;
esac
grep -q "$token" "$run_dir/login.log" && { echo "the token leaked into the login output" >&2; exit 1; }
ls -l "$demo_home/.config/pathcreators/credentials.json"

step "Done. Screenshots: $run_dir/screenshots"
