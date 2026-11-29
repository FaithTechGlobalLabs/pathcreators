# ADR-004: A GitHub App creates team repos and adds members as outside collaborators

- **Status:** Accepted (orchestrator decision under ADR-011, 2026-11-29). Proven against a local fake GitHub; the limits marked *confirm at go-live* need one real call each once the org exists.
- **Date:** 2026-11-29
- **Deciders:** Orchestrator (ADR-011 autonomy), on the evidence of spike E02.S3.T1
- **Story / task:** E02.S3.T1
- **Requirements:** A-4, D-14, C-7, C-11, GIT-01 to GIT-08, INT-02, NFR-01
- **Related:** ADR-005 (where the deploy lands), implementation-plan §3.2 (githubkit, GitHub App)

## Context and problem

Each team creates one private repository in FaithTech's GitHub organisation from a starter template (GIT-01). Every builder is invited with write access as an outside collaborator, not an org member (D-14). Access follows team membership (GIT-04). Invite status shows on the team page (GIT-05). The deploy workflow is wired to the team's namespace without credentials in the repo (GIT-03, GIT-08). The intake checks that a GitHub username exists (INT-02).

A-4 asks whether a FaithTech GitHub App can do all of that, whether the invitation-accepted webhook arrives, and whether the org plan allows enough private-repo collaborators for D-04 (50 teams × 6 = 300 builders).

There is no org yet, so the spike built the client against a fake GitHub that serves the same endpoints in the same JSON shapes, signs webhooks the same way and hosts real git repositories ([spike README](../../spikes/E02.S3/README.md)).

## Decision drivers

- No personal tokens and no human account in the loop (NFR-01). Credentials are rotatable and scoped.
- Least privilege: the platform can change team repos and nothing it doesn't need.
- Builders see only their own team's repo, and need no paid seat (D-14).
- Invite status from events, not heavy polling. GitHub rate limits are shared by every team at an event.
- Every step is retryable, because the orchestrator retries failed steps (PROV-02).

## Considered options

1. **GitHub App owned by the FaithTech org, installed on the org.** Short-lived installation tokens, fine-grained permissions, webhooks signed with the App's secret.
2. **Personal access token of a machine user.** Rejected: a person-like account with a long-lived token. A classic PAT is broad. A fine-grained PAT still belongs to a user, and that user needs org owner rights and may need a seat.
3. **OAuth App acting as an org admin.** Rejected: user tokens again, and coarse scopes.
4. **Builders as org members instead of outside collaborators.** Rejected by D-14. Members see org-internal repos, take seats on paid plans, and org invitations are limited to 50 per day for a new org (500 later).

## Decision outcome

**Chosen option:** Option 1. The client is `spikes/E02.S3/pc_github` (githubkit 0.14). It moves to the backend in E07.S2.

Decisions taken with it (orchestrator, 2026-11-29):

- **Dedicated org.** Team repos live in a dedicated FaithTech-owned GitHub org on **GitHub Free**. D-14's "no paid seats" holds only on Free (see Limits).
- **Repos before the event.** Teams create their repos before the event, so 50 creations don't land in the same hour and hit the secondary limit (TBX-05 lists it as a to-do).
- **Actions minutes.** Budget them for now (see Limits). Self-hosted runners stay an option at go-live.
- **Registry (E07.S2).** Each team pushes to its own repository's GHCR package (`ghcr.io/<org>/<repo>`) with the workflow run's own `GITHUB_TOKEN` (`packages: write`), which GitHub scopes to that one repository: no push credential is stored anywhere (ADR-005's GHCR option). The cluster pulls with a read-only `ghcr-pull` Secret (`kubernetes.io/dockerconfigjson`) in the team's namespace, made by the repository reconciler from an App installation token limited to that repository with `packages: read`; tokens last an hour, so a periodic job rewrites it before it expires, until the event's end plus a grace period. The template's Deployment and the namespace's `default` ServiceAccount reference it. *Confirm at go-live* that GHCR accepts installation tokens for pulls; if not, a fine-grained token per event behind the same interface (`team_repos/registry.py`).

### The App

| Setting | Value |
| --- | --- |
| Owner | The dedicated org that holds the team repos (see "Which org" below) |
| Installed on | That org only, **All repositories**, so repos the App creates are in scope at once |
| Webhook URL | `https://<zone>/api/github/webhook` (staging and production each have their own App) |
| Webhook events | `member`, `organization` (later `workflow_run` for deploy status, GIT-07/GIT-09) |

Repository permissions:

| Permission | Level | Why |
| --- | --- | --- |
| Administration | Read and write | Create repos from the template, add, list and remove collaborators and invitations, make the repo public at close |
| Contents | Read | Read the template, wait for the first commit, clone in CI checks |
| Metadata | Read | Mandatory. Get a repo, check a collaborator |
| Secrets | Read and write | Store the deploy wiring as Actions secrets (GIT-03, GIT-08) |
| Variables | Read and write | Store the non-secret deploy settings as Actions variables: `PC_IMAGE`, `PC_IMAGE_PULL`, `PC_TEAM`, `PC_NAMESPACE`, `PC_APP_HOST` (E07.S2). The API key is `actions_variables`; GitHub's REST description doesn't list it in the app-permissions schema yet (*confirm at go-live*) |
| Packages | Read | Mint the read-only, repository-scoped installation token behind each team namespace's `ghcr-pull` Secret (E07.S2, see "Registry" below; *confirm at go-live* that GHCR accepts it) |
| Actions | Read | *Later (E07)*: deploy status for the team page (GIT-07, GIT-09) |

Organisation permissions:

| Permission | Level | Why |
| --- | --- | --- |
| Members | Read | Needed to subscribe to `member` and `organization` events (*confirm at go-live*) |

Not requested: Workflows (the template's workflow is copied by "generate", not pushed by the App; *confirm at go-live* that generate works without it), Contents write, any user permission.

The spike enforces this mapping in the fake: the tests run with exactly these permissions and pass, and `test_missing_permission_is_reported` shows a missing Administration permission surfaces as `PermissionMissingError`. The mapping of endpoints to permissions is our reading of GitHub's docs; the first real run confirms it.

### Flow

1. **Username check (INT-02).** `GET /users/{username}`. Valid only if it exists and `type` is `User` (not an org or a bot). Store the numeric **user id** with the login: logins can be renamed, ids cannot, and webhooks carry the id.
2. **Create (GIT-01).** `POST /repos/{org}/pathcreators-template/generate` with `private: true`.
   - The repo name carries a key derived from the event and team (`<event>-<team>-<key>`), so slug pairs such as `bn1` + `x-lumen` and `bn1-x` + `lumen` cannot collide. In E07 the key is the team's immutable id, and the platform stores the repo id it gets back.
   - The copy is asynchronous: the repo exists at once but stays empty (409 "Git Repository is empty") for a few seconds, so the client polls the first commit.
   - A retry after a timeout finds the repo by name and returns it if it was made from our template, or fails with `RepoNameTakenError` if not. "Name taken" is recognised from the structured validation error (`errors[].field == "name"`), with the message text as a fallback.
3. **Wire (GIT-03, GIT-08).** Fetch the repo's Actions public key and store sealed-box-encrypted secrets. Nothing is committed.
   - Production (as built in E07.S2): the Actions secret `PC_KUBECONFIG` (the deploy ServiceAccount's kubeconfig, ADR-005; its token lasts at most 72 h and never past the event's end plus 24 h, and is re-issued when less than 24 h remain), and the Actions variables `PC_IMAGE`, `PC_IMAGE_PULL`, `PC_TEAM`, `PC_NAMESPACE`, `PC_APP_HOST`. No registry credential: see "Registry".
   - Local stand-in: `PC_REGISTRY_PULL` instead of `PC_REGISTRY_TOKEN`. The k3d registry needs no login, but the cluster pulls it under another name than the runner pushes to.
4. **Invite (GIT-03).** `PUT /repos/{org}/{repo}/collaborators/{username}` with `permission: push`. 201 returns the invitation, 204 means "already a collaborator".
5. **Accept.** The builder accepts in GitHub. GitHub sends `member` with action `added` ("a user accepted an invitation"), `changes.role_name.to = write`.
6. **Status (GIT-05).** `GET .../collaborators/{username}` (204 = accepted), otherwise `GET .../invitations`, following the `Link` header's pages: pending, **expired** (after 7 days), or not invited. "Resend" deletes the old invitation and invites again.
7. **Leave (GIT-04).** Accepted: `DELETE .../collaborators/{username}` (GitHub sends `member.removed`). Still pending: delete the invitation.

### Webhooks

- The API service mounts the receiver router at `/api/github/webhook`.
- It verifies `X-Hub-Signature-256` (HMAC-SHA256 of the raw body with `github_webhook_secret`, constant-time compare) before parsing. A missing or wrong signature gets 401.
- It drops a delivery whose `X-GitHub-Delivery` GUID it has already recorded.
- It validates the payload against GitHub's schema (githubkit's webhook models), hands a `CollaboratorEvent` or `OrgMembershipEvent` to the sink, and answers 202. It never calls GitHub inline, because GitHub waits at most 10 seconds.
- The GUID is recorded **only after the sink succeeded**. In E07 that is the same transaction as the event row, with a unique constraint on the GUID. If the sink fails, the receiver answers 500, so a redelivery of the same GUID is processed, not dropped.
- GitHub does not redeliver failed deliveries by itself. A periodic job (every 15 minutes) re-checks only repos with pending invitations: one `GET .../invitations` per repo. That covers missed deliveries for about 200 requests an hour at 50 teams.
- `organization` events (`member_added`, `member_removed`, `member_invited`) are parsed too. They are unused while builders are outside collaborators, but they show when an owner adds a builder to the org by hand.

Proof:

- `tests/test_github_flow.py::test_invite_accept_webhook_and_push`: a signed `member.added` arrives, status becomes accepted, the builder can push, an outsider cannot clone.
- `::test_receiver_rejects_bad_signatures_and_duplicates`: forged, unsigned and tampered deliveries get 401; a duplicate is ignored.
- `::test_malformed_signature_headers_get_401`: malformed signature headers, non-ASCII ones included, get 401.
- `::test_failed_delivery_is_processed_when_redelivered`: a sink failure gives 500, and the redelivery is accepted.
- `::test_invitations_are_followed_across_pages`, `::test_installation_token_is_renewed_before_it_expires`, `::test_expired_installation_token_is_refused`.
- The scripted run: `spikes/E02.S3/evidence/03-github.txt`.

Error texts. GitHub does not document the 422 body for the invitation limit or a missing seat, nor the exact text for "name already exists". The fake's texts for those are assumptions, marked in the code. The client matches on the status and on structured fields where they exist, and the text only as a fallback (*confirm at go-live*).

### Limits

Values are from GitHub's documentation as known on 2026-11-29. Where the REST description bundled in githubkit quotes them, that is noted. Rows marked *confirm at go-live* need one real check.

| Limit | Value | Source | What we do |
| --- | --- | --- | --- |
| Repository invitations | **50 per repository per 24 h** (no limit for org members) | REST docs, "Add a repository collaborator" (quoted in githubkit's generated docstring) | 6 per team is far below. Resends count, so cap "resend" at 3 per member per day. The 422 body text is not documented: the client treats 422 with "limit" or "seat" as `CollaboratorLimitError` (*confirm at go-live*) |
| Private-repo collaborators, GitHub Free org | **Unlimited** collaborators on unlimited private repos | GitHub pricing, GitHub Free for organizations since April 2020 (*confirm at go-live*) | 300 builders fit at no cost |
| Private-repo collaborators, paid per-seat plans (Team, Enterprise Cloud) | Each outside collaborator with access to a private repo **takes a paid seat** | GitHub docs, "About per-user pricing" (*confirm at go-live*) | 300 seats on Team (USD 4 per user per month as known) is about USD 1,200 a month. D-14's "no paid seats" holds **only on GitHub Free**. See "Which org" |
| Invitation lifetime | Expires after **7 days** | GitHub docs on repository invitations (*confirm at go-live*) | Invite at most 7 days before the event, or show "expired" and resend. `test_expired_invitation_and_resend` |
| Org invitations (not used) | 50 per 24 h, 500 if the org is over a month old or paid | REST docs, "Create an organization invitation" (quoted in githubkit) | A reason not to make builders org members |
| REST primary limit | Installation: **5,000 requests per hour**, plus 50 per hour per repo and per user above 20, up to 12,500 (15,000 on Enterprise Cloud) | "Rate limits for the REST API" | One event needs about 2,500 requests, plus the polling fallback above |
| REST secondary limits | At most 100 concurrent requests, 900 points per minute, **80 content-creating requests per minute and 500 per hour** | "Rate limits for the REST API" | Creating a repo, inviting 6 and writing 4 secrets is about 15 content-creating requests. 50 teams clicking **Create repository** in the same hour is about 750, **over 500 per hour**. The client paces mutations (one at a time, 1 s apart, GitHub's best-practice advice). A short wait is retried once; a long one raises `RateLimitError(retry_after)`, so the job is rescheduled, not a worker blocked. **Decision: teams create repos before the event** (TBX-05 lists it) |
| App JWT | At most 10 minutes; `iat` 60 s in the past against clock drift | "Authenticating as a GitHub App" | githubkit signs and caches it |
| Installation token | Valid 1 hour | Same | githubkit caches and renews it |
| Webhook delivery | 10 s timeout, no automatic redelivery | "Handling webhook deliveries" (*confirm at go-live*) | 202 at once, plus the polling fallback |
| Actions minutes, private repos | GitHub Free: **2,000 minutes per month**, Team 3,000; public repos are free | "About billing for GitHub Actions" (*confirm at go-live*, pricing changes often) | 50 teams × 30 pushes × about 3 min is about 4,500 minutes per event: **over the free quota**. **Decision: budget it.** An org spending limit of about USD 20 per event covers the overage (about USD 0.008 per Linux minute, last known list price, *confirm at go-live*). Self-hosted runners in the cluster stay an option at go-live; they would also let the Kubernetes API be IP-restricted (ADR-005) |
| 2FA | If the org requires 2FA, outside collaborators without 2FA cannot accept and are removed | GitHub docs, "Requiring two-factor authentication in your organization" (*confirm at go-live*) | Don't require 2FA at org level for the builds org, or tell builders in the intake. GitHub already requires 2FA of most contributors |

### Which org

The App needs Administration (write) on **every** repository of the org it is installed on. If that were FaithTech's main org, a leaked App key could change all of FaithTech's repos.

**Decision:** a **dedicated FaithTech-owned org for team repos** on GitHub Free (name to choose, for example `faithtech-builds`), plus a sandbox org for staging (implementation-plan §7). This keeps the blast radius small, keeps outside collaborators free (D-14 holds only on Free), and keeps team repos out of FaithTech's own org. The requirements say "the FaithTech GitHub org", so the wording there should follow (a requirement change for the owner). Nothing in the code depends on the org's name.

### Consequences

**Good:**

- No personal credentials. Tokens last an hour, the key can be rotated, and the permissions are minimal and listed.
- Webhooks give live invite status. A small polling job covers missed deliveries.
- Builders need only a free GitHub account and see only their repo.
- Every client method is idempotent, and every failure becomes one of four typed errors that a job can retry or report.
- The fake (`spikes/E02.S3/fakegithub`) checks its JSON against GitHub's own schema and hosts real git repos, so E07 can test the whole repo path offline.

**Bad:**

- Administration (write) on all repos of the org: the reason for a dedicated org.
- Actions minutes for private repos run out at the D-04 scale. Budgeted, about USD 20 per event.
- Burst repo creation can hit the secondary limit, which is why repos are created before the event. Creation is a queued job with back-off.
- If the builds org ever moves to a paid plan, outside collaborators cost a seat each.

## Go-live

1. Create the dedicated GitHub org for team repos, on GitHub Free, and a sandbox org for staging. Account: a FaithTech owner.
2. Org settings: base permission "No permission". Allow repository administrators to invite outside collaborators. Decide the 2FA requirement (see Limits).
3. Register the GitHub App, owned by the org, one per environment ("PathCreators", "PathCreators Staging"):
   - webhook URL `https://<zone>/api/github/webhook`;
   - a new random webhook secret (32 bytes or more);
   - the permissions and events above;
   - "Only on this account".
4. Save the App's credentials as files, named as the platform reads them (already in `config/secrets.manifest.yaml`):
   - `.secrets/github_app_id`: the App ID;
   - `.secrets/github_app_private_key`: the generated private key's PEM contents;
   - `.secrets/github_webhook_secret`: the webhook secret.

   For clusters, CD puts them into the `pathcreators-app` Secret: GitHub environment secrets `PC_GITHUB_APP_ID`, `PC_GITHUB_APP_PRIVATE_KEY` and `PC_GITHUB_WEBHOOK_SECRET` (see ci-cd.md).
5. Install the App on the org: **All repositories**.
6. Create `pathcreators-template` in the org from `templates/` (E07) and tick "Template repository".
7. One real run of the spike's client to confirm each *confirm at go-live* row. Run it against the sandbox org: set `PC_GITHUB_API_URL=https://api.github.com` and the org name.
8. Actions minutes: set a spending limit on the builds org (about USD 20 per event, *confirm at go-live*), or set up self-hosted runners instead (ADR-005).

## Links

- Spike: [`spikes/E02.S3/`](../../spikes/E02.S3/README.md). Client `pc_github/`, fake `fakegithub/`, tests `tests/test_github_flow.py`, `tests/test_fake_conformance.py`, run log `evidence/03-github.txt`
- GitHub REST description: <https://github.com/github/rest-api-description> (the source of githubkit's models)
- GitHub docs: "Add a repository collaborator", "Rate limits for the REST API", "Best practices for using the REST API", "Authenticating as a GitHub App", "Validating webhook deliveries", "Handling webhook deliveries", "About per-user pricing", "About billing for GitHub Actions"
- ADR-005: the deploy identity whose kubeconfig becomes `PC_KUBECONFIG`

## Amendment (2026-11-29)

The App also needs **Actions: read (E10.S2)**, so that Claude and the team page can show the failed step's log after a deploy fails. See go-live G-34.
