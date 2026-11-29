# shellcheck shell=bash
# team_names EVENT TEAM: the Kubernetes, Postgres and GitHub names of one team.
#
# Slugs alone collide: event "bn1" + team "x-lumen" and event "bn1-x" + team "lumen" would
# both be "bn1-x-lumen". Each name therefore ends in a key derived from the pair, hashed from
# "<event>/<team>" ("/" cannot appear in a slug, so the input is unambiguous). In E07 the key
# is the team's immutable id from the platform DB (team-<event-id>-<team-id>); the readable
# slugs stay for people. Sets: TEAM_KEY, TEAM_NS, TEAM_DB (also the role), TEAM_REPO.
team_names() {
  local event=$1 team=$2 v
  for v in "$event" "$team"; do
    [[ "$v" =~ ^[a-z0-9]([a-z0-9-]{0,18}[a-z0-9])?$ ]] || { echo "invalid slug: $v" >&2; return 2; }
  done
  TEAM_KEY=$(printf '%s/%s' "$event" "$team" | sha256sum | cut -c1-10)
  TEAM_NS="team-${event}-${team}-${TEAM_KEY}"                 # <= 5+20+1+20+1+10 = 57 chars
  TEAM_DB="t_${event//-/_}_${team//-/_}_${TEAM_KEY}"          # <= 63 bytes, a Postgres identifier
  TEAM_REPO="${event}-${team}-${TEAM_KEY}"
}
