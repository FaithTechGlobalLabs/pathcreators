#!/usr/bin/env bash
# Promote images by digest: add a new tag to exactly the image another tag points at,
# without rebuilding or re-uploading layers.
#
#   scripts/promote-images.sh <registry> <from-tag> <to-tag>
#
# CD tags what passed staging as staged-<sha>; production deploys only digests found under
# that tag, and then tags them production. Prints the promoted digests.
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/.." && pwd)
registry=${1:?usage: promote-images.sh <registry> <from-tag> <to-tag>}
from=${2:?usage: promote-images.sh <registry> <from-tag> <to-tag>}
to=${3:?usage: promote-images.sh <registry> <from-tag> <to-tag>}
registry=${registry%/}

digests=$("$repo_root/scripts/image-digests.sh" "$registry" "$from")
while IFS='=' read -r name digest; do
  src="$registry/pathcreators-$name@$digest"
  docker buildx imagetools create --tag "$registry/pathcreators-$name:$to" "$src" >/dev/null 2>&1 || {
    echo "promote-images: could not tag $src as :$to" >&2
    exit 1
  }
done <<<"$digests"

# The new tag must resolve to the very same digests.
after=$("$repo_root/scripts/image-digests.sh" "$registry" "$to")
if [ "$after" != "$digests" ]; then
  echo "promote-images: :$to does not match :$from after promotion" >&2
  exit 1
fi
echo "promote-images: :$from -> :$to"
printf '%s\n' "$digests"
