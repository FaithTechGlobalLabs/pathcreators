# PathCreators: handover

**For:** the project owner · **From:** Claude (orchestrator, ADR-011) · **Date:** 2026-11-30

**In one line:** PathCreators is built, tested and running on real DigitalOcean staging.
**Production is not live**: it needs your accounts, a domain and people, and agents may not
create those ([ADR-011](../adr/ADR-011-autonomous-local-first-delivery.md)). The path is
[go-live.md, Order to go live](go-live.md#order-to-go-live), and the signed-off
[launch checklist](launch-checklist.md) says which line waits on what.

| Page | What it is |
| --- | --- |
| [launch-checklist.md](launch-checklist.md) | Every launch line: READY with evidence, or BLOCKED-ON-OWNER with its go-live row |
| [go-live.md](go-live.md) | What you do to go live: which secret, which command, which account |
| [status.md](status.md) | Final delivery status |
| [../plan/index.md](../plan/index.md) | The plan and its progress |
| [../runbook/README.md](../runbook/README.md) | The event manager's runbook |

## 1. What PathCreators is

PathCreators is a sub-service of FaithTech's Pathfinder. Every team at a FaithTech build night
gets a ready-made toolbox: **Creator** (a branded terminal app that runs Claude Code) with AI
through the PathCreators AI gateway, a GitHub repository with CI/CD, its own Kubernetes
namespace, database and web address, design inspiration from Mobbin, and a Miro board. Event
managers run the whole event from one console, and everything closes cleanly afterwards.

## 2. What was built, epic by epic

Each epic file holds its stories, acceptance criteria and **Demo** lines. Demos run in
`just test` unless marked.

| Epic | What works | Demo |
| --- | --- | --- |
| [E01](../plan/epics/E01-walking-skeleton.md) Running skeleton | `just up` runs the stack; CI checks every change; local staging on k3d with Envoy Gateway (ADR-012) and promotion by image digest. | `just up`; `just deploy-local-staging` |
| [E02](../plan/epics/E02-proven-foundations.md) Proven foundations | Spikes answered the M0 questions: Claude Code through our gateway, a shared Mobbin account, a GitHub App repo plus a live app with its own DB, own sign-in, Miro, installer trust. M0 was GO ([ADR-013](../adr/ADR-013-m0-go-no-go.md)). | [`spikes/`](../../spikes/) |
| [E03](../plan/epics/E03-pathfinder-look-and-feel.md) Looks like Pathfinder | Brand discovery from the public site, and a branded, accessible shell. A text wordmark until FaithTech approves a lockup (G-40). | [`docs/brand/`](../brand/) |
| [E04](../plan/epics/E04-events-and-teams.md) Sign in, events, teams | Email magic link plus one-time code (ADR-006); events with dates, time zones, budgets and audit; leaders form teams and invite people. | `frontend/e2e/auth-demo.spec.ts`, `events-demo.spec.ts`, `teams-demo.spec.ts` |
| [E05](../plan/epics/E05-teams-arrive-prepared.md) Teams arrive prepared | Intake with verified GitHub usernames, a summary for managers, approval, the domain-event outbox and the worker. | `frontend/e2e/intake-demo.spec.ts`, `intake-summary-demo.spec.ts` |
| [E06](../plan/epics/E06-build-with-claude.md) Build with Claude | `creator login` (device flow), builder tokens, the AI gateway (encrypted keys, provider pool, failover, translation, metering, quotas, rate limits, event window), Creator with its plugin, status line and signed updates. | `backend/tests/db/test_creator_demo.py`, `test_quota_demo.py`, `test_routing_demo.py`, `cli/demo/e06s5/demo.sh` |
| [E07](../plan/epics/E07-teams-ship-their-app.md) Teams ship their app | An approved team gets a namespace, database and web address; the leader creates the repository; a push to `main` puts the app live with its own DB; access follows membership. | `backend/tests/db/deploy/test_push_to_live.py` |
| [E08](../plan/epics/E08-brainstorm-together.md) Brainstorm (Miro) | A board per team through our own Miro app (ADR-007). | `backend/tests/fakes/miro/` and its tests |
| [E09](../plan/epics/E09-guided-by-the-skill.md) FaithTech skill | The skill guides a team from idea to deployed app; persona dry runs and a review pack. | `backend/tests/db/test_faithtech_skill_demo.py` |
| [E10](../plan/epics/E10-design-and-context-in-claude.md) Design and context in Claude | Mobbin through the design gateway (`/inspire`), the team's environment as MCP tools, inspiration search on the team page, deploy status in Creator. | `frontend/e2e/inspiration-demo.spec.ts`, `backend/tests/team_context/` |
| [E11](../plan/epics/E11-one-place-to-start.md) One place to start | The team page says what to do next; help requests and `creator doctor --send`; WCAG 2.1 AA key flows. | `frontend/e2e/readiness-demo.spec.ts`, [audit](../accessibility/audit-E11.S3.md) |
| [E12](../plan/epics/E12-run-the-event.md) Run the event | Console overview, actions (approve, suspend, quota, retry, sign out a computer), alerts by email and chat, admin screens for keys, upstreams and prices. | `frontend/e2e/console-overview-demo.spec.ts`, `console-actions-demo.spec.ts`, `backend/tests/db/test_alerts_demo.py` |
| [E13](../plan/epics/E13-close-cleanly-within-budget.md) Close within budget | AI access ends with the event; repos archived, copied and offered to the leader; apps and databases removed on timers; hard per-team spend caps. | `backend/tests/db/test_event_close_demo.py`, `test_team_close_demo.py` |
| [E14](../plan/epics/E14-safe-at-event-scale.md) Safe at event scale | Isolation suite, gateway HA and k6 load test, metrics, dashboards, Sentry and alerts, the signed release pipeline, privacy (retention, export, delete), and the pre-pilot adversarial review. | `just isolation`, `just observability-demo` (local staging), `just release-dry-run` |
| [E15](../plan/epics/E15-pilot-and-launch.md) Pilot and launch | The event runbook, a simulated pilot with real processes (and on real staging), this launch package. | [`docs/pilot/retro.md`](../pilot/retro.md) |

**Coming:** a page about how PathCreators was built (branch `feat/build-story-page`).

## 3. Run it end to end locally

Needs Docker, `just`, `uv`, Node 22 with pnpm 9, Go 1.27 and gitleaks. On this Mac, first
`unset VIRTUAL_ENV` (the shell inherits an unrelated one) and put Postgres 16's tools on the
path.

```sh
git clone /Users/macbosh/ITC/faithtech/pc-remote.git pathcreators && cd pathcreators
unset VIRTUAL_ENV; export PATH=/opt/homebrew/opt/postgresql@16/bin:$PATH
just init-secrets            # dev-only secrets into .secrets/ (git-ignored)
just up                      # Postgres, Redis, Mailpit, API, web app
open http://127.0.0.1:58173  # "API: healthy · DB: connected"; sign in with any email
open http://127.0.0.1:58026  # Mailpit: the sign-in email and code
(cd backend && uv run python -m pathcreators.domain.users grant --email <you> --role admin)
just backend::worker         # in another terminal: jobs, outbox, team environments
just cli::build              # ./cli/bin/creator for this computer
just test                    # the full suite (section 6)
just down
```

Then: **Events → Create an event**, register a team, fill the intake, approve it in the
console. Team environments need a cluster: `just local-staging-up` and
`just deploy-local-staging` (one k3d cluster; see
[local-staging.md](../engineering/local-staging.md)). The whole journey with real processes
(gateway, fake upstreams, Creator and real Claude Code) is the pilot harness:
`cd backend && PC_PILOT_FULL=1 uv run pytest tests/pilot/test_pilot_full.py -s`
([harness.md](../pilot/harness.md)).

## 4. Real staging on DigitalOcean

| What | Where |
| --- | --- |
| Web app and API | <https://staging.pathcreators.estephanbe.com> |
| AI gateway | <https://gateway.staging.pathcreators.estephanbe.com> |
| Team apps | `https://<team>.<event>.apps.staging.pathcreators.estephanbe.com` |
| Runbook, results, teardown | [staging-on-digitalocean.md](../engineering/staging-on-digitalocean.md) |

**Verified 2026-11-30 13:01:** `/` 200 and `/api/health` 200 (`healthy`, database `connected`,
schema `084cb9b140ee`); `scripts/smoke-test.sh` passes with TLS verified; the gateway answers
401 without a token. One Let's Encrypt certificate (`YE1`) covers the apex and
`*.staging…`; it expires **2027-02-28** and cert-manager renews it. Both names resolve to the
load balancer 157.245.20.90. Earlier the same day: 16 of 16 smoke checks
(sign-in, a team environment, Creator and a Claude request through the public gateway, team
pods kept out of the platform DB and cache, a team app on its own wildcard certificate) and the
pilot's staging run.

**What staging is not:** it has no GitHub org, email provider, AI keys, Mobbin or Miro. It uses
in-cluster Mailpit, a mock Anthropic upstream and the fake GitHub mode. Alerts notify nobody
(G-10). The DNS-01 token is still the full account token (G-44).

**Cost:** about **$174 a month** at rest (2 small system nodes, 1 teams node, 3 small managed
databases, registry, load balancer), up to about $270 with the teams pool at 3. Billing is
hourly.

**Teardown:** [staging-on-digitalocean.md §8](../engineering/staging-on-digitalocean.md#8-teardown-reverse-order-check-that-nothing-is-left-behind):
Helm releases and team namespaces, then `terraform destroy` in `20-cluster` and `10-infra`,
check nothing is left, then remove the three NS records for
`staging.pathcreators.estephanbe.com` in Cloudflare. Back up the state before and after.

## 5. Decisions

**Your decisions (owner)**

| Decision | Record |
| --- | --- |
| PathCreators is internal; Anthropic API key pool plus other providers; no Claude subscription seats; the shared Mobbin account; own sign-in | [ADR-010](../adr/ADR-010-internal-use-upstreams-and-accounts.md) |
| Full autonomy, local-first delivery: build everything against stand-ins; going live is a list for you | [ADR-011](../adr/ADR-011-autonomous-local-first-delivery.md) |
| A DigitalOcean account dedicated to PathCreators staging, and `staging.pathcreators.estephanbe.com` delegated to it | [staging-on-digitalocean.md](../engineering/staging-on-digitalocean.md), G-44 |

**Architecture decisions (ADRs)**

| ADR | Decision |
| --- | --- |
| [001](../adr/ADR-001-upstream-mix.md) | Upstream mix: Anthropic API key pool first, cloud Claude and other providers behind it |
| [002](../adr/ADR-002-gateway-approach.md) | Our own AI gateway proxy, not LiteLLM |
| [003](../adr/ADR-003-mobbin-distribution.md) | Mobbin through a design gateway from one organisation account (option A) |
| [004](../adr/ADR-004-github-app-outside-collaborators.md) | A GitHub App creates team repos; builders are outside collaborators |
| [005](../adr/ADR-005-team-namespace-and-database.md) | A namespace, deploy identity, per-event TLS and a database per team; per-event merged Gateways on DOKS |
| [006](../adr/ADR-006-own-sign-in.md) | Our own accounts: email magic link plus one-time code |
| [007](../adr/ADR-007-miro-boards.md) | A Miro board per team through our own Miro app |
| [008](../adr/ADR-008-provider-pool.md) | An upstream provider pool with translation and a capability gate |
| [009](../adr/ADR-009-creator-branding.md) | Creator brands Claude Code through its extension points ("runs Claude Code") |
| [010](../adr/ADR-010-internal-use-upstreams-and-accounts.md) | Internal use, upstreams and accounts (owner) |
| [011](../adr/ADR-011-autonomous-local-first-delivery.md) | Autonomous, local-first delivery (owner) |
| [012](../adr/ADR-012-gateway-api-envoy.md) | Gateway API with Envoy Gateway, not the retired ingress-nginx |
| [013](../adr/ADR-013-m0-go-no-go.md) | M0: GO |
| [014](../adr/ADR-014-deploy-status-oidc.md) | Team workflows report deploys with a GitHub Actions OIDC token. **Still "Proposed"** in the file, though the code uses it |

**Orchestrator decisions** (recorded in [status.md](status.md) and the go-live rows): installer
trust is a checksum-verified install with an RSA-signed `SHA256SUMS`, no certificates for
launch (G-22); a dedicated GitHub org on GitHub Free for team repos, repos created before the
event (ADR-004); the text wordmark until FaithTech approves (G-40); the Mobbin and Miro stories
done against fakes (G-20, G-21); E15.S3 is done when this checklist is complete and staging is
verified, because production can't be built.

## 6. Quality evidence

**Tests.** A fresh clone of `main` (`4ed5c74`, E15.S2 merged) on this Mac, `just init-secrets && just test`,
2026-11-30: **green** (exit 0).

| Suite (`just test` step) | Result |
| --- | --- |
| Secret guards, dev-stack portability, migration heads | all pass; one Alembic head (`084cb9b140ee`) |
| Scripts and Helm chart (`test-scripts`) | 105 passed |
| Backend, pytest (`backend::test`) | 2,417 passed, 37 skipped (k3d-only tests without `PATHCREATORS_TEST_KUBECONFIG`, and one Linux-only) |
| Frontend unit, Vitest (`frontend::test`) | 674 passed in 57 files |
| Frontend browser, Playwright with axe (`frontend::e2e`) | 301 passed, 45 skipped |
| Creator, Go with the race detector (`cli::test`) | 15 packages ok (267 top-level tests) |

An earlier run on `b6ba939`, with another story's CI running on the same machine, had 2
backend failures out of 2,415, both timing or cleanup flakes that pass alone (section 8).

**Plan and secrets checks (2026-11-30):** `dag.py check`: 55 stories, 163 tasks, no cycles,
deps and zones valid. `update_progress.py --check`: up to date. `gitleaks git` over the full
history of `main` (199 commits): no leaks.

**Security.** [Threat model](../security/threat-model.md) (F-01 … F-19) and the
[pre-pilot adversarial review](../security/pre-pilot-review.md) (R-01 … R-60): every
fix-before-pilot finding is fixed with a test that fails without the fix, or accepted with a
reason and the go-live row that closes it. The isolation suite covers namespaces, databases,
repos and tokens.

**Accessibility.** [Audit](../accessibility/audit-E11.S3.md): axe finds no violations in any
key-flow state, in both themes, on desktop and phone; keyboard-only and accessibility-tree
suites pass. A person still has to do the VoiceOver pass (G-42).

**Pilot** (simulated, [retro](../pilot/retro.md); post-fix run `pilot-20261130-095514`):

| Metric | Target | Value | Verdict |
| --- | --- | --- | --- |
| M-1 builders with a first AI reply before the build | 100 % | 2/2 | pass |
| M-2 install to first reply | ≤ 10 min | slowest 4.4 s (stand-in devices) | pass |
| M-3 personal AI accounts needed | 0 | 0 of 4 | pass |
| M-4 intakes complete before the event | 100 % | 1/1 team | pass |
| M-5 AI requests accepted over quota or after close | 0 | 0 of 27 | pass |
| M-6 peak upstream use | tracked | 28 % of 50 req/min | tracked |
| M-7 teams over their spend cap | 0 | 0 of 1 ($8.98 of $50) | pass |
| M-8 members with repo access | 100 % | 1/1 (members with a GitHub username) | pass |
| M-9 close steps on time | 100 % within 24 h | 1/1 (compressed time) | pass |

On real staging (`pilot-20261130-093159-do-staging`): M-1 to M-7 pass (M-2 slowest 14 s over
the internet); M-8 fails by design (no GitHub org); M-9 not measurable yet (real time).

## 7. What is not done, and why

| Not done | Why | Go-live |
| --- | --- | --- |
| **Production** | No production DigitalOcean team, domain, GitHub org, email provider or AI keys. Agents never spend money, create accounts or touch public DNS (ADR-011). | G-1 … G-12, G-44 |
| **The pilot with real people** | No real team, laptops or observers during the build. The simulation met every exit criterion; the real pilot is the first event on the real stack. | G-45 |
| **Vendor sign-offs** | Mobbin licence for team-page search, FaithTech brand and skill approval, Anthropic and Mobbin emails (optional). | G-20b, G-40, G-41, human-inputs §3 |

**Your top 10 actions, in order** (the full list is [Order to go live](go-live.md#order-to-go-live)):

1. Create the GitHub repo and push `main` (G-1); set up Actions environments and secrets (G-4).
2. Create the production DigitalOcean team with billing, its own registry, a billing alert and a Spaces state bucket; fix the production Terraform first (pod CIDR, DB boundary, registry) (G-2, G-44).
3. Delegate the production domain to DigitalOcean and create the scoped DNS-01 token (G-3).
4. Set up the email provider with SPF, DKIM and DMARC (G-5).
5. Apply production, generate the app secrets, grant the first admin (G-6, G-7).
6. Create the GitHub org (Free) and one App per environment, and the template repo (G-8, G-8b, G-8c, G-34).
7. Teams cluster and databases: policies, worker secret, close-copy folder, per-event DNS (G-9, G-11, G-11b, G-12, G-32).
8. Anthropic workspace with a spend limit and keys; check prices and limits (G-23, G-25, G-27).
9. Alert receivers, Sentry, and a named on-call person (G-10, G-30).
10. Signing key and the first signed Creator release, pinned in the API; run the device matrix (G-26, G-29, G-31, G-43 (1)). Then the real pilot (G-45).

## 8. Follow-ups

**From the build (flaky or leaky tests)**

- `tests/db/test_auth_sign_in.py::test_links_and_codes_expire_after_15_minutes`: `expires_at` comes from Python's clock and `created_at` from the database's `now()` (transaction start), so under load the lifetime reads 900.1 s and the `<= 900` check fails. Harmless for users; take both from one clock.

- `tests/db/test_team_approval.py::test_two_dispatchers_never_deliver_twice_and_a_slow_event_blocks_nobody`: a timing assumption (fast < 0.4 s) fails under load; failed once in a full run, passes alone.
- An unclosed asyncpg connection is collected late in the full backend run (an unraisable warning on `test_team_approval`); not reproducible alone. Find it with `-X tracemalloc`.

**Deferred from the pilot retro** ([fix list](../pilot/retro.md#4-fix-list))

| ID | Item |
| --- | --- |
| P-4 | `just release-device-matrix` fails on Apple-silicon Macs (the amd64 PowerShell image crashes under emulation) |
| P-5 | Local staging under Docker disk pressure evicts the gateway; `local-staging.sh` should lower eviction thresholds or warn |
| P-6 | A Creator build per server, including staging, in the release pipeline (G-26) |
| P-7 | Check the `upstream_unhealthy` alert reaches on-call in a sustained outage (G-10) |
| P-8 | Requirement wording: M-8 "all members", per-team refusal counts (M-5), a requeued close step's due time (M-9) |
| P-10 | `/inspire` with a real model and Claude Code's on-demand MCP tools (part of R-53's manual run) |

**Review nits and accepted residuals** (from [status.md](status.md) history and the
[pre-pilot review](../security/pre-pilot-review.md#final-dispositions))

- The gateway doesn't count quota and window refusals per team (they never reach usage records).
- A re-run close copy keeps its first due time and looks 14 days late.
- `creator config server` still saves silently (installers call it without a terminal).
- A read-only-locked team database can still create large objects (bounded by the 120 % stop and the disk alert).
- After the pilot: F-10 and F-12 (screen-reader wording), F-14, F-17's Windows `PATH` cleanup, F-18's signing-key rollover, R-26's per-/64 IPv6 buckets, F-11's remaining premiums, R-36's `rewrap` of close-copy headers, the console button for removing a member (R-15).
- `creator_signing_private_key` is named in [code-signing.md](../vendor/code-signing.md) but is not in `config/secrets.manifest.yaml` (it lives in GitHub's `release` environment). Add it to the manifest, or say there that release secrets live in GitHub.
- ADR-014 is still marked "Proposed".

## 9. Where everything lives

| What | Where |
| --- | --- |
| Main checkout | `/Users/macbosh/ITC/faithtech/pathfinder-hackathon-management` (branch `main`) |
| Remote (stand-in for GitHub, G-1) | `/Users/macbosh/ITC/faithtech/pc-remote.git` (local bare repo) |
| Story worktrees | `/Users/macbosh/ITC/faithtech/pc-worktrees/<story>` (removed when a story merges) |
| Orchestrator tools and agent rules | `/Users/macbosh/ITC/faithtech/pc-tools/` (`AGENT_RULES.md`, `close_story.sh`, `tick.py`, the `golive_*.py` row scripts) |
| Staging Terraform state (live) | `/Users/macbosh/ITC/faithtech/pc-tfstate/staging/<root>/terraform.tfstate` (`chmod 700`/`600`; holds passwords) |
| State backups | `/Users/macbosh/ITC/faithtech/pc-tfstate-backup/` (one per apply) |
| Secrets | `.secrets/` in the main checkout (git-ignored). Staging's app secrets live in the cluster's Secrets; the `.secrets/staging-do/` folder the deploy wrote (mock CA, app secrets) is no longer on this disk, so regenerate it before redeploying staging from scratch |
| CI logs from the merge queue | `/tmp/pc-logs/` (temporary) |

**History.** Built on bosh (a Linux workstation) from 2026-11-28 to 30, finished on this Mac.
