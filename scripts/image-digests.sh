#!/usr/bin/env bash
# Print the registry digests of the two PathCreators images for a tag:
#
#   scripts/image-digests.sh <registry> <tag>
#   backend=sha256:…
#   web=sha256:…
#
# Fails if either image is missing. Deploys pin these digests (helm-deploy.sh
# --backend-digest/--web-digest), so a tag that moves later cannot change what runs.
set -euo pipefail

registry=${1:?usage: image-digests.sh <registry> <tag>}
tag=${2:?usage: image-digests.sh <registry> <tag>}
registry=${registry%/}

for name in backend web; do
  ref="$registry/pathcreators-$name:$tag"
  digest=$(docker buildx imagetools inspect "$ref" --format '{{json .Manifest}}' 2>/dev/null \
    | python3 -c 'import json, sys; print(json.load(sys.stdin)["digest"])' 2>/dev/null) || digest=""
  case "$digest" in
    sha256:*) echo "$name=$digest" ;;
    *) echo "image-digests: $ref not found" >&2; exit 1 ;;
  esac
done
