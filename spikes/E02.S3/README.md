# E02.S3 spike: a team gets a repo and a live app

Evidence for [ADR-004](../../docs/adr/ADR-004-github-app-outside-collaborators.md) (GitHub) and
[ADR-005](../../docs/adr/ADR-005-team-namespace-and-database.md) (cluster + DB). There is no GitHub org
and no cloud, so both run against local stand-ins:

| Real thing | Stand-in here |
| --- | --- |
| GitHub REST API, webhooks, git hosting | `fakegithub/`: the endpoints PathCreators uses, in GitHub's documented JSON shapes, HMAC-SHA256-signed webhooks, real bare git repos over smart HTTP |
| GitHub Actions run of the team repo | `cluster/run-workflow.sh`: checks the repo out, receives its Actions secrets, runs the repo's own `deploy/deploy.sh` |
| DOKS + DO load balancer + Let's Encrypt | k3d cluster `pc-e02s3`, built by the platform's `scripts/local-staging.sh` + `infra/terraform/envs/local` |
| DO Managed Postgres "teams" | Postgres 16 in namespace `pathcreators-teams-db` |
| DOCR | the k3d registry |

## Layout

| Path | What | Later home |
| --- | --- | --- |
| `pc_github/` | GitHub App client (githubkit): installation auth, usernames, repo from template, Actions secrets, collaborators, limits, webhook receiver | backend, E07.S2 |
| `fakegithub/` | the fake GitHub; `fakegithub.testing.running_fake_github()` starts it for a test | shared test fake, E07.S2 |
| `sample-app/` | the template repo's content: a page that reads its own DB, Dockerfile, manifests, workflow | `templates/`, E07 |
| `cluster/team/` | the team namespace template and the per-team SQL | team-namespace chart, E07.S1 |
| `cluster/*.sh` | build, provision, deploy, verify, tear down | orchestrator jobs, E07 |
| `cost/estimate.py` | cost per team on DigitalOcean (estimate) | ADR-005 |
| `evidence/` | output of the last full run | |

## Run it

T1 (no cluster needed, about 25 s):

```sh
cd spikes/E02.S3 && uv sync --locked
.venv/bin/python -m pytest -q          # client against the fake, shape conformance, cost arithmetic
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

T1 + T2, the whole story in one command (3 to 8 minutes, longer on the first image pulls; ports
59080-59091 on 127.0.0.1):

```sh
spikes/E02.S3/cluster/spike.sh all     # cluster, event + 2 teams, GitHub flow, 2 deploys, all checks
spikes/E02.S3/cluster/spike.sh down    # delete the cluster and registry
```

The scripts act only on the cluster `pc-e02s3`. They read `PC_E02S3_*` overrides (ports, domain), ignore
any `PC_STAGING_*` or `KUBECONFIG` the shell inherited, and refuse a kubeconfig that points at another
cluster (`tests/test_cluster_guard.py`). Team names carry a key derived from event and team, so slug
pairs like `bn1` + `x-lumen` and `bn1-x` + `lumen` never collide (`cluster/names.sh`).

`all` writes `evidence/0*.txt`. Steps can be run one by one: `up`, `provision bn1 lumen orbit`,
`github bn1 lumen orbit`, `deploy bn1 lumen`, `verify bn1 lumen orbit`. Then open the demo page:

```sh
. spikes/E02.S3/cluster/env.sh
curl --cacert .run/e02s3/ca.crt https://lumen.bn1.apps.e02s3.pathcreators.localtest.me:59083/
```

**On a busy shared host** k3s may die at start with `too many open files`: every k3s node and pod
uses inotify instances of the host's root user (`fs.inotify.max_user_instances`, often 128). Without
changing the host, run the same command in a throwaway KVM VM (Ubuntu 24.04 cloud image, Docker, the
host's own k3d/kubectl/helm/terraform/uv binaries):

```sh
spikes/E02.S3/cluster/vm.sh all        # boot, spike.sh all inside, copy evidence back, power off
spikes/E02.S3/cluster/vm.sh tunnel     # (while the VM runs) host 127.0.0.1:59080-59083 -> VM
```

The evidence in `evidence/` was produced this way.

## What is proven, and where

| Acceptance criterion | Proof |
| --- | --- |
| App creates a repo from a template and invites an outside collaborator by username | `tests/test_github_flow.py::test_create_repo_from_template_gives_a_clonable_repo`, `::test_invite_accept_webhook_and_push`; `evidence/03-github.txt` |
| The accept webhook arrives (signed, verified) | `::test_invite_accept_webhook_and_push`, `::test_receiver_rejects_bad_signatures_and_duplicates`; `evidence/03-github.txt` |
| Private-repo collaborator limits are known | ADR-004 "Limits"; `::test_invitation_limit_per_repo`, `::test_paid_plan_seat_limit`, rate-limit tests |
| Sample app deploys via (local) GitHub Actions into a quota-limited, isolated namespace with wildcard TLS and its own DB | `evidence/04-deploy.txt`, `evidence/05-verify.txt` (`cluster/verify.sh`) |
| Cost per team estimated | `cost/estimate.py`, ADR-005 |

Secrets: the fake App's key and webhook secret are generated per run and written to
`.run/e02s3/fakegh/secrets/` under the names production uses (`github_app_id`,
`github_app_private_key`, `github_webhook_secret`). DB passwords and deploy tokens are generated at
runtime, live only in the cluster and `.run/`, and are never printed.
