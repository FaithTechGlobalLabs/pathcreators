#!/usr/bin/env bash
# The last line of a deploy whose database migration failed: what to do next, by what
# app/migrate.py said. deploy/deploy.sh pipes the migration's output in; you don't need to run
# it yourself.
#
#   deploy/migration-advice.sh < what-the-migration-printed
set -uo pipefail
said=$(cat)
case "$said" in
  *"failed, so nothing in it was kept"*)
    echo "Nothing in that file ran, so fix the file it names in migrations/ (don't add a new one: this one would fail again), then push again."
    ;;
  *"was changed after it ran"* | *"the file is gone"*)
    echo "That file already ran on your database: put it back exactly as it was, and make your change in a new file in migrations/. Then push again."
    ;;
  *)
    echo "Do what the migration says above, then push again."
    ;;
esac
