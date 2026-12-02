#!/usr/bin/env bash
# Build the two PathCreators images and optionally push them.
#
#   scripts/build-images.sh --registry <registry> --tag <tag> [--push]
#
#   <registry>/pathcreators-backend:<tag>   api, worker, gateway, migrations (backend/Dockerfile)
#   <registry>/pathcreators-web:<tag>       static web app and user guide on nginx
#                                           (frontend/Dockerfile, built from the repo root)
#
# Used by CD (.github/workflows/cd.yml, registry.digitalocean.com/<name>) and by
# scripts/deploy-local-staging.sh (the k3d registry on 127.0.0.1). Never push to a public
# registry. Extra `docker build` flags can be passed in PC_DOCKER_BUILD_ARGS.
# PC_BUILD_CACHE=registry (CD) builds with buildx and keeps a layer cache in the registry
# as <image>:buildcache, so unchanged layers are not rebuilt on the next run.
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/.." && pwd)
registry="" tag="" push=0
while [ $# -gt 0 ]; do
  case "$1" in
    --registry) registry=${2%/}; shift 2 ;;
    --tag) tag=$2; shift 2 ;;
    --push) push=1; shift ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
[ -n "$registry" ] && [ -n "$tag" ] || { sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }

revision=$(git -C "$repo_root" rev-parse HEAD 2>/dev/null || echo unknown)
version=$(git -C "$repo_root" describe --tags --always --dirty 2>/dev/null || echo 0.0.0-dev)

build() {
  local name=$1 context=$2 dockerfile=${3:-$2/Dockerfile}
  local ref="$registry/$name:$tag"
  echo "==> building $ref"
  if [ "${PC_BUILD_CACHE:-}" = registry ]; then
    [ "$push" -eq 1 ] || { echo "PC_BUILD_CACHE=registry needs --push" >&2; exit 2; }
    # shellcheck disable=SC2086 # PC_DOCKER_BUILD_ARGS is a list of flags
    docker buildx build ${PC_DOCKER_BUILD_ARGS:-} \
      --build-arg "VERSION=$version" --build-arg "REVISION=$revision" \
      --cache-from "type=registry,ref=$registry/$name:buildcache" \
      --cache-to "type=registry,ref=$registry/$name:buildcache,mode=max" \
      --file "$dockerfile" --tag "$ref" --push "$context"
    return
  fi
  # shellcheck disable=SC2086 # PC_DOCKER_BUILD_ARGS is a list of flags
  DOCKER_BUILDKIT=1 docker build ${PC_DOCKER_BUILD_ARGS:-} \
    --build-arg "VERSION=$version" --build-arg "REVISION=$revision" \
    --file "$dockerfile" --tag "$ref" "$context"
  if [ "$push" -eq 1 ]; then
    echo "==> pushing $ref"
    docker push --quiet "$ref"
  fi
}

build pathcreators-backend "$repo_root/backend"
# The web image also builds the user guide (docs/guide), so its context is the repository root,
# narrowed by frontend/Dockerfile.dockerignore.
build pathcreators-web "$repo_root" "$repo_root/frontend/Dockerfile"
