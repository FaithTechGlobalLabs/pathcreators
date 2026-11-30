# Team repositories (E07.S2, E07.S6)

Each approved team gets one private repository in the builds org, made from the starter
template (`templates/team-repo`), with every member invited as an outside collaborator with
write access (GIT-01 … GIT-06, D-14, ADR-004).

## Flow

1. The environment reaches `AwaitingRepo` (E07.S1). The team page's **Repository** section
   shows **Create repository** to the leader, with a name suggestion
   (`<event>-<team>-<6 hex of the team id>`), and lists builders without a verified GitHub
   username (they don't block it).
2. The leader clicks (`POST /api/team-repository/teams/{id}`). The name is reserved in
   `team_repositories` (unique), and `orchestrator.framework.service.request_part` queues the
   team-requested `repository` part: `AwaitingRepo` → `CreatingRepo`. Audited.
3. The worker runs `orchestrator/reconcilers/repository.py` → `sync.RepositoryWorker.create`:
   generate from the template (private); wait for GitHub's copy; store `PC_KUBECONFIG` (a
   72-hour token of the namespace's `deploy` ServiceAccount) as a secret of the repository's
   `live` environment, which only runs on `main` may use (F-03; any repository-wide copy is
   deleted) with `PATHCREATORS_GITHUB_ENVIRONMENTS=required` (GitHub Team or Enterprise; a
   refusal fails the part with a setup error). The default `off`, for ADR-004's GitHub Free org
   (no private-repo environments), keeps it repository-wide, logs
   `team_repos.deploy_secret_repository_wide` once per org and shows managers a warning on the
   repository section (`deploy_secret_scope = repository`). The mode is a setting, never
   guessed from GitHub's answers. The template's job takes its environment from the
   `PC_DEPLOY_ENVIRONMENT` variable: `live` in `required`, deleted in `off`, so on a Free org
   the job names no environment. And
   `PC_IMAGE`, `PC_IMAGE_PULL`, `PC_TEAM`, `PC_NAMESPACE`, `PC_APP_HOST` (the hostname the
   `web_address` part claimed) and `PC_API_URL` (where deploys are reported, E07.S4) as Actions
   variables;
   invite every member whose intake has a `github_verified` id (re-resolved by id first).
   Success: `Ready`. Failure: retries with backoff, then `Failed`; the leader's button tries
   again. A name GitHub already has for something else gets `-2`, `-3`... A private copy of
   the template already under the name is adopted only if it is our own lost creation (its
   description carries the random nonce our earlier attempt for that name sent); then every direct
   collaborator and invitation not belonging to a team member is removed. Anyone else's copy
   is refused (`Failed`, with a message for the manager; `team_repository.adoption_refused`)
   (F-07).
4. Invite status: signed `member` webhooks (`/api/github/webhook`, deduplicated by delivery
   GUID in the same transaction), plus `team_repos.poll_invitations` every 15 minutes for open
   invitations. "Resend" (leader or event manager for anyone, or a member for their own
   invitation; 3 a day per member) withdraws the old invitation and sends a new one.
5. Membership (GIT-04, E07.S6): repo access follows **team membership**, not the builder flag
   (GIT-03, GIT-06). Every change reaches GitHub within one run of `team_repos.sync_members`
   (every minute; GIT-04 asks for 5):
   - **join / username verified later**: `intake.github_verified` (emitted by the intake when a
     member saves a username GitHub confirms) asks for a sync; the new id is invited.
   - **leave / removed**: `team.member_left` / `team.member_removed` mark the member's
     accounts `removing` at once; the sync takes the access or invitation away.
   - **username change** (another verified account): `intake.github_verified` carries
     `previous_github_user_id`; the old account is marked `removing` and removed, the new one
     invited. `intake.github_unverified` (replaced by a name GitHub didn't confirm, or cleared)
     removes the old one. A GitHub rename of the same id changes nothing.
   - **builder flag**: no effect on access.
   - **right away**: the worker dispatches the outbox and hosts the orchestrator (E05.S3), so
     the subscriber also queues the sync job after its commit (sharing the periodic run's lock
     `periodic:team_repos.sync_members`); the change reaches GitHub in seconds.
   - **safety net**: every run also compares the team's verified ids with the rows, so a member
     who already had a verified id, or an event that was missed, costs at most one interval.
   - **any state**: removals run for every repository GitHub has, whatever the environment's
     state (`creating_repo`, `failed`...). Invitations wait for Ready or Active (the creation
     itself invites everyone).
   - **GitHub down while re-saving**: a member who saves the login they already have verified
     while GitHub can't answer keeps their verified account (the intake changes nothing).

   Every invite and removal is audited (`team_repository.member_invited`,
   `team_repository.member_removed` with `reason`: `left_team` (also left and joined again),
   `account_changed` or `team_not_approved`, `team_repository.invite_failed`, `team_repository.removal_failed`).
   Every GitHub call goes through the worker's one client, so its mutation pacer (one per
   installation, a second apart) spaces them.
   A removal GitHub refuses (403, 422) becomes `removal_failed` and is retried with backoff
   (15 min doubling, at most a day). A team withdrawn or rejected before the event loses all
   access and its wiring is forgotten (the part's teardown); the repository stays for the close
   policy (E13). If the team is approved again, **Create repository** re-uses it and wires the
   new namespace.
   **Deploy credential (F-03)**: a leave, removal or account change (or a withdrawal or
   rejection once the event has started, when the namespace stays) also marks the deploy
   credential for replacement. Once no removal is still in flight, the sync recreates the
   namespace's `deploy` ServiceAccount, which invalidates every token minted for it, and
   writes a fresh `PC_KUBECONFIG` (`team_repository.deploy_credential_rotated`). A
   `removal_failed` row doesn't hold it up: the rotation is also audited as
   `team_repository.rotated_with_access_left` and logged as a warning, and the removal, once
   it succeeds, asks for another rotation. It can't stop a workflow someone committed before
   leaving from reading each fresh copy (threat model F-03, residual).
6. Credentials: `team_repos.renew_credentials` (every 10 minutes) re-issues `PC_KUBECONFIG`
   when less than 24 h remain and rewrites `ghcr-pull` before its hour is up, while the team
   is Ready or Active, until the event's end plus 24 h.

## Creator (E07.S3)

`creator setup` gets the repository onto the builder's computer (INS-06) and `creator doctor`
checks it (INS-10). Creator signs in with a builder token, not a web session
(`api/creator_repository.py`, `creator.py`):

* `GET /api/creator/repository`: the stage, the repository's page, clone address and invitation
  page (`<page>/invitations`), and this builder's own invitation status;
* `POST /api/creator/repository/resend`: a new invitation for this builder (same daily limit).

Members can resend their own invitation (from Creator or the team page); resending anyone
else's stays with the leader and the event's managers.

Creator hands git only `https://github.com/<owner>/<name>.git` with plain names, rebuilt from
`full_name` (anything else from the server is refused before git runs). The fake GitHub is
allowed only with `CREATOR_GITHUB_URL` pointing at this computer while the PathCreators server
is on this computer too.

The token reaches only its own team as its owner (`service.TokenHolder`: no event roles).
PathCreators never handles the builder's GitHub credentials: git on their computer signs in by
itself (see `cli/internal/setup/steps/repo.go`).

## The template's pins

`templates/team-repo` pins `actions/checkout` by commit (with the release in a comment) and the
base image by digest. To update: `git ls-remote https://github.com/actions/checkout
refs/tags/<tag>` for the commit; `docker pull python:3.12-alpine` then `docker image inspect
python:3.12-alpine --format '{{index .RepoDigests 0}}'` for the digest. A unit test fails if a
pin is a tag.

## Settings (`PATHCREATORS_TEAM_REPO_*`)

| Setting | Default | Meaning |
| --- | --- | --- |
| `team_repo_image_registry` | `ghcr.io/{org}` | Where workflows push (`<this>/<repo>`). Local: `127.0.0.1:59021/teams` |
| `team_repo_image_pull_registry` | same | The registry as the cluster names it. Local: `k3d-pc-e01s2-registry:5000/teams` |
| `team_repo_apps_domain` | `apps.pathcreators.localtest.me` | Fallback for `PC_APP_HOST` (`<team>.<event>.<this>`); set `apps.<zone>` |
| `team_repo_api_url` | `auth_public_base_url` | `PC_API_URL`: PathCreators' public address, where workflows report deploys |
| `team_repo_kubernetes_api_url` | the orchestrator's | The API address runners use in `PC_KUBECONFIG`; set the cluster's public endpoint |
| `team_repo_deploy_token_hours` | 72 | Longest deploy token |
| `team_repo_credential_grace_hours` | 24 | Credentials are renewed until this long after the event ends |
| `team_repo_deploy_renew_before_hours` | 24 | Re-issue `PC_KUBECONFIG` when less than this remains |
| `team_repo_pull_credentials` | `auto` | `github-app` (`ghcr-pull` from a repo-scoped App token), `none` (registry without login), `auto` (`github-app` for `ghcr.io`) |
| `team_repo_pull_renew_before_minutes` | 30 | Rewrite `ghcr-pull` when less than this remains |
| `team_repo_credential_check_interval_seconds` | 600 | Renewal job interval |
| `team_repo_populate_timeout_seconds` | 60 | Wait for the template copy |
| `team_repo_sync_interval_seconds` | 60 | Membership sync (GIT-04: within 5 minutes) |
| `team_repo_poll_interval_seconds` | 900 | Invitation polling fallback |
| `team_repo_resends_per_day` | 3 | Resends per member per 24 hours |

Plus `PATHCREATORS_GITHUB_TEMPLATE_REPO` (default `pathcreators-template`) and the secret file
`github_webhook_secret` (GitHub settings).

## Tests

`tests/db/test_team_repository.py` (the story demo and the rules, against the fake GitHub with
real git repositories), `tests/db/test_team_repo_membership_sync.py` (the E07.S6 demo: join,
leave and account change reach GitHub within 5 minutes of simulated time), `tests/unit/test_github_repos.py` (the client),
`tests/unit/test_team_repos.py` (names, wiring, webhooks, the template),
`tests/db/test_creator_repository.py` (the Creator endpoints, and the E07.S3 demo with the real
`creator` binary).
