# ADR-014: Team workflows report deploys with a GitHub Actions OIDC token

- **Status:** Accepted (orchestrator, 2026-11-30: implemented and merged with E07.S4, exercised in the E15.S2 pilot)
- **Date:** 2026-11-29
- **Deciders:** E07.S4 agent (ADR-011 autonomy); for review by the orchestrator
- **Story / task:** E07.S4.T1, E07.S4.T3
- **Requirements:** GIT-07, GIT-08, HOST-02, NFR-01
- **Related:** ADR-004 (the GitHub App, repo secrets and variables), ADR-005 (deploy identity, per-event TLS)

## Context and problem

Every push to a team repository's `main` runs the template's workflow, which deploys the app into the team's namespace (ADR-005). The team page has to show each deploy and its status (GIT-07). So the workflow calls PathCreators at the start and at the end of each run.

That callback must be authenticated per repository. Otherwise anyone could mark any team's deploy green or red. Team members control their repository and its workflow, so whatever credential the workflow holds can also be printed and used outside GitHub by anyone with push access.

## Decision drivers

- Nothing long-lived to store, rotate or leak (NFR-01, GIT-08).
- A leaked credential reaches one repository's deploy records and nothing else.
- No change to the GitHub App's permissions, and as little extra wiring per repository as possible.
- It works the same against the local stand-in (ADR-011).

## Considered options

1. **HMAC with a per-team secret.** The platform writes a random secret as an Actions secret on each repository. The workflow signs its report body, and the platform checks the signature with the stored copy.
2. **GitHub Actions OIDC token.** The workflow gets `permissions: id-token: write` and asks GitHub's token service for a short-lived JWT with our audience. GitHub signs it, and it names the repository (by its numeric id), the commit, the branch and the run. The platform verifies the signature against GitHub's published keys.
3. **GitHub `workflow_run` webhooks** to the App, with no callback at all. This needs the Actions permission and the `workflow_run` event on the App. A run's job status arrives, but only through the App's webhook path, and the deploy details (which commit is live) have to be read back from GitHub.

## Decision outcome

**Chosen option:** Option 2, the OIDC token.

- No secret exists anywhere, so there is nothing to store, encrypt, rotate or renew. Option 1 needs a stored secret per team, one more sealed-box write per repository, and renewal and teardown handling.
- The token lasts minutes and is bound to one repository id. The worst a team member can do with one is mark their own team's deploy as succeeded or failed.
- The commit, the run and the log link come from claims GitHub signed, not from the request body. The body carries only `started`, `succeeded` or `failed`, plus an optional short note.
- The repository id maps to the team through `team_repositories.github_id`. Renaming a repository doesn't break that, and a repository in another org is refused when `github_org` is set.

How it works:

- **Template.** `deploy/report.sh` requests the token from `ACTIONS_ID_TOKEN_REQUEST_URL` with `audience=pathcreators-deploy`, masks it, and POSTs it to `$PC_API_URL/api/deployments/report`. A report that can't be sent only prints a warning, so it never fails a deploy.
- **API.** `pathcreators/deployments/oidc.py` checks the token: RS256 from a published key, `iss`, `aud`, expiry with 60 s leeway, the required claims, the branch (`refs/heads/main`), the workflow (`job_workflow_ref` is `<repo>/.github/workflows/deploy.yml@refs/heads/main`) and the trigger (`event_name` is `push` or `workflow_dispatch`). Keys are cached for an hour. An unknown key id fetches them again at most once a minute, and a failed fetch backs off (5 s doubling to 5 min), so forged key ids or a GitHub outage can't make us hammer GitHub. Each token works once: its `jti` is kept until it expires (`deployment_token_uses`, in the same transaction as the record), so a captured token can't be replayed, for example to turn a failure into a success. Records are idempotent per run attempt, and the status never moves backwards.
- **Workflow permissions.** Only the deploy job gets `id-token: write` and `packages: write`; the workflow's default is `contents: read`.
- **Run workflow** (`workflow_dispatch`) redeploys `main` as it is and reports like a push. Its secret scan checks the current files; a push's scan checks the commits it added.
- **Local stand-in.** `tests/fakes/actions` signs tokens the way GitHub's token service does and serves its keys. The template's real workflow runs against it, unchanged.

### Consequences

**Good:**

- No secret to store or rotate. Revoking access needs nothing more than removing the repository from `team_repositories`.
- The same code path runs locally and on GitHub. Only the issuer URL differs.

**Bad:**

- The API depends on reaching `token.actions.githubusercontent.com` for keys. Cached keys cover short outages. A cold start during an outage answers 503, and the deploy itself is not affected.
- The workflow needs the Actions variable `PC_API_URL`, which the repository wiring writes (`team_repo_api_url`, or `auth_public_base_url`).
- A team member can still report false statuses for their own team. The deploy is real either way, and the page links to the run's log on GitHub.

## Links

- `backend/src/pathcreators/deployments/` (README, `oidc.py`, `service.py`), `backend/src/pathcreators/api/deployments.py`
- `templates/team-repo/deploy/report.sh`, `.github/workflows/deploy.yml`
- Tests: `tests/unit/test_deployments_oidc.py`, `tests/db/test_deployments.py`, `tests/unit/test_template_deploy.py`, `tests/db/deploy/test_push_to_live.py`
- GitHub docs: "About security hardening with OpenID Connect", "Configuring OpenID Connect in cloud providers"
