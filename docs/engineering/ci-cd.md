# CI and CD

## CI: every pull request and every push to main

`.github/workflows/ci.yml` has seven jobs. Each job runs exactly one `just` recipe, and `just ci` runs all seven. **A green `just ci` on your machine means a green CI.** `scripts/tests/test_workflows.py` fails if the two ever drift apart.

| Job | Recipe | What it checks |
| --- | --- | --- |
| Plan checks | `just ci-plan` | `docs/plan/tools/dag.py check`, `update_progress.py --check` |
| Secret scan | `just ci-secrets` | gitleaks over every commit of the branch |
| Backend | `just ci-backend` | ruff, ruff format, mypy --strict, one Alembic head, pytest (DB tests via testcontainers), **pip-audit** on `uv.lock` |
| Frontend | `just ci-frontend` | ESLint, Prettier, tsc, Vitest, Playwright + axe (Chromium), production build, **API contract** (`just api-client-check`), **pnpm audit** |
| CLI | `just ci-cli` | gofmt, go vet, staticcheck, `go test -race`, **govulncheck** |
| Scripts | `just ci-scripts` | secret guards, script portability (bash 3.2), tests for the deploy/secrets/CI tooling (`scripts/tests`) |
| Infrastructure | `just ci-infra` | actionlint, Terraform (fmt, validate, mocked `terraform test`, tflint), `helm lint --strict` + render for every environment, alert rules (`promtool check`/`test rules`, in Docker) and dashboards (`infra/helm/pathcreators/tests/check-observability.sh`) |

Helm is pinned to 3.22.1 (`azure/setup-helm`). The other tools CI downloads (gitleaks, actionlint, tflint) are pinned and checked against a SHA-256 in `scripts/ci/install-tools.sh`. Developers can install them the same way: `scripts/ci/install-tools.sh gitleaks actionlint tflint`. Every third-party action is pinned to a commit SHA.

**Audits.** Any known vulnerability fails the build: pip-audit and govulncheck at any severity, pnpm audit at `low` and above. Fix it by upgrading the dependency under the dependency-file protocol (see [zones.md](../plan/zones.md)).

## The isolation suite (E14.S1)

The isolation suite proves NFR-02 against the staging stand-in: cross-namespace, cross-DB, cross-repo and cross-team token checks, including the PathCreators MCP tools. It lives in `backend/tests/isolation/`, and [docs/security/threat-model.md §7](../security/threat-model.md#7-isolation-suite-nfr-02) describes what it covers. It runs in three places:

| Where | How | Cluster part |
| --- | --- | --- |
| Every CI run | `just ci-backend` runs `backend/tests/isolation` with the rest of pytest | skipped: hosted runners have no cluster |
| `.github/workflows/isolation.yml` | `just ci-isolation`, on pull requests and on demand. It runs only when the repository variable `PC_ISOLATION_RUNNER` names a self-hosted runner that can reach the stand-in. If that runner has no k3d, also set the secret `PC_ISOLATION_KUBECONFIG`. | required: a missing cluster fails the job |
| Local staging | `just isolation` (or `just ci-isolation`). The post-receive hook runs it after every good deploy when `<bare>.git/pc-local-staging.env` sets `PC_DEPLOY_ISOLATION=1`. | required |

The isolation job is a separate workflow, not a `ci.yml` job, so `just ci` keeps working on a machine without a cluster. The suite:
- refuses any API server except the stand-in's (port `PC_STAGING_API_PORT`, default 59020);
- creates only `pc-e14s1-*` namespaces and cluster objects, and deletes them when it ends;
- runs one at a time (a workflow concurrency group, and a lock in `scripts/isolation/run.sh`).

## The API contract

The frontend's types come from the backend's OpenAPI document:

1. `just api-client` exports `app.openapi()` to `frontend/src/api/generated/openapi.json` (no server or database needed) and runs openapi-typescript to produce `schema.d.ts`. Commit both.
2. `pnpm run build` regenerates `schema.d.ts` from the committed `openapi.json` before compiling.
3. `just api-client-check` (CI) regenerates both into a temporary folder and fails with a diff if the committed files are stale. In plain terms: change an endpoint without running `just api-client`, and CI goes red.

Use the typed client from `frontend/src/api/client.ts` (`api.GET('/api/health')`, `Schemas['HealthResponse']`). Never edit `src/api/generated/` by hand.

## CD: main → staging, tags → production

`.github/workflows/cd.yml`. CI runs once per push to `main`, here, not also from `ci.yml`.

**On a push to `main`:**

1. **ci**: the CI workflow above, reused. Nothing deploys unless it passes.
2. **images**: `scripts/build-images.sh --registry $DO_REGISTRY --tag $GITHUB_SHA --push` pushes `pathcreators-backend` and `pathcreators-web` to DOCR. It builds with buildx and keeps a layer cache in the registry (`<image>:buildcache`), so unchanged layers are not rebuilt. Registry credentials last 20 minutes.
3. **staging** (`deploy.yml`):
   1. `scripts/image-digests.sh` resolves the digests of `:<sha>`.
   2. `scripts/k8s-secrets.sh apply --strict` writes the GitHub environment secrets `PC_<NAME>` into the `pathcreators-app` Secret. If one the environment needs is missing, the deploy fails.
   3. `scripts/helm-deploy.sh --env staging --backend-digest … --web-digest …` runs `helm upgrade --install --atomic --wait`, and the pods pull `image@sha256:…`. **The migration Job runs first** as a pre-install/pre-upgrade hook. If it fails, the deploy fails and the previous release stays live.
   4. `scripts/smoke-test.sh https://$APP_HOST --browser` checks that TLS is valid, that `/api/health` reports healthy and connected, and that the page renders "API: healthy · DB: connected".
   5. `scripts/promote-images.sh` tags exactly those digests `staged-<sha>`. Nothing is rebuilt.

**On a `v*` tag** (gated by the `production` environment's required reviewers), **production** does not build anything:

1. It fails unless the tagged commit is on `main`.
2. It resolves the digests under `staged-<sha>`, meaning the images that passed staging for this commit. A commit that never passed staging cannot reach production.
3. It deploys those digests with the same secrets, deploy and smoke steps, then tags them `production`.

A deploy is never cancelled halfway; a newer push waits in the queue. The merge-to-live time on DigitalOcean can only be measured at go-live. Locally, the same build, deploy and smoke scripts take the times below, so the 15-minute target leaves wide headroom for CI (`just ci`: about 1–2 minutes locally) and GitHub runner start-up.

### The local stand-in

There is no GitHub remote or DigitalOcean account yet (ADR-011). The same three scripts run against local staging instead:

- **`just deploy-local-staging`** builds, pushes to the k3d registry, runs the migration hook and rolls out, then smoke-tests `https://staging.pathcreators.localtest.me:<port>`.
- **`scripts/git-hooks/post-receive-local-staging`** is the stand-in for "deploy on merge to main" on a local bare remote. A push to `main` queues a background deploy and returns at once. A lock ensures only one deploy runs at a time, and a burst of pushes ends with one deploy of the newest commit. Output goes to `<bare>.git/pc-deploy.log`. To install it: `ln -s "$PWD/scripts/git-hooks/post-receive-local-staging" <bare>.git/hooks/post-receive`. Put any `PC_STAGING_*` overrides in `<bare>.git/pc-local-staging.env`. Add `PC_DEPLOY_ISOLATION=1` there to run the isolation suite after each good deploy. Its result goes to the same log, and a failure never undoes the deploy.

Measured on local staging:

| Run | Date | Result |
| --- | --- | --- |
| One-line copy change pushed to a bare remote with the hook, warm Docker layer cache | 2026-11-28 | visible on the local staging URL **20 s** after `git push` |
| `just deploy-local-staging` with `PC_DOCKER_BUILD_ARGS="--no-cache --pull"` | 2026-11-29 | **34 s** end to end |

The second run had no Docker layer cache and pulled fresh base images, but BuildKit's uv and pnpm download caches were warm. A machine with nothing cached also has to download every dependency; that has not been measured.

## Creator releases and the weekly compatibility check (E14.S4)

- `.github/workflows/release.yml`: on a `v*` tag of a commit on main, builds, optionally signs
  (macOS, Windows), seals and verifies Creator and the FaithTech plugin, and uploads them to the
  release storage the API serves. It never creates a GitHub release. Local stand-in:
  `just release-dry-run`. Details and go-live secrets: `cli/release/README.md`.
- `.github/workflows/compat.yml`: every Monday, installs the latest Claude Code and runs
  Creator + plugin against the fake upstream; a failure opens (or comments on) an issue. Local:
  `just compat-smoke`.
- Device results and the manual go-live matrix: [device-matrix.md](device-matrix.md).

## Go live

The GitHub org (H2) and DigitalOcean (H3) need these, after [infrastructure.md](./infrastructure.md#go-live-build-staging-on-digitalocean):

1. **Push the repo to GitHub.** CI then runs on every pull request. Protect `main`: require the CI checks and a review.
2. **Repository variable** `DO_REGISTRY` = `registry.digitalocean.com/pathcreators` (or the name used in 10-infra).
3. **Repository secret** `DIGITALOCEAN_ACCESS_TOKEN`. Use a token that can read the cluster and push to the registry, ideally not the Terraform one.
4. **Environments** `staging` and `production`. Give `production` required reviewers and a deployment rule for `v*` tags. In each environment set:
   - variables: `DOKS_CLUSTER` (`pathcreators-staging` or `pathcreators-production`, from the 10-infra output `cluster_name`) and `APP_HOST` (`staging.pathcreators.faithtech.com` or `pathcreators.faithtech.com`);
   - secrets: `PC_SESSION_SECRET`, `PC_CREDENTIALS_MASTER_KEY`, `PC_BUILDER_TOKEN_PEPPER`, `PC_MAGIC_LINK_SECRET`, `PC_MOBBIN_API_KEY`, `PC_GITHUB_APP_ID`, `PC_GITHUB_APP_PRIVATE_KEY`, `PC_GITHUB_WEBHOOK_SECRET`, `PC_MIRO_ACCESS_TOKEN`, `PC_SMTP_PASSWORD`, `PC_SENTRY_DSN` (see [observability.md](./observability.md#go-live)). Generate the first three with `openssl rand -base64 32`, different for each environment. The rest come from their owners. Empty ones are skipped and listed by name in the log.
5. Merge to `main`, then watch the CD run and https://staging.pathcreators.faithtech.com.
