# Pilot retro: Lamplight at "Pilot Build Night" (E15.S2.T3)

**Held:** 2026-11-30, the same day as the run, in the format of [plan §8](plan.md#8-retro-format).
**Who:** the agent that ran the pilot, standing in for the observers (ADR-011: no real people
during the build). The orchestrator agrees the fix list ("deferred by agreement").
**Input:** the recorded runs in [results/](results/), their timelines (inside each JSON), the
runbook ([docs/runbook/](../runbook/README.md)) as followed for each incident, and E14.S6's
pilot runbook gate ([pre-pilot-review.md](../security/pre-pilot-review.md#pilot-runbook-gate)).

| Run | What | Verdict |
| --- | --- | --- |
| [`pilot-20261130-092352`](results/pilot-20261130-092352.md) | Full run on this Mac, before the fixes | PASS (all of M-1 … M-9), one problem found (P-1) |
| [`pilot-20261130-095514`](results/pilot-20261130-095514.md) | Full run again after the P-1 fix | PASS |
| [`pilot-20261130-093159-do-staging`](results/pilot-20261130-093159-do-staging.md) | The URL-pointable phases on real DigitalOcean staging (`https://staging.pathcreators.estephanbe.com`) | Every step ran; M-8 FAIL there by design (no GitHub org), M-9 not measurable yet |

## 1. Metrics review

Final values are from the post-fix run (`pilot-20261130-095514`); the pre-fix run had the same
verdicts.

| Metric | Target | Value | Verdict | Evidence, and anything that passed on a technicality |
| --- | --- | --- | --- | --- |
| M-1 | 100 % of builders who ran the installer | 2/2 | pass | Both builders' first `ok` gateway request came before build start (Creator sign-in, setup, a real `claude -p` reply). |
| M-2 | ≤ 10 min | slowest 4.4 s | pass | **Technicality:** stand-in devices. `install.ps1` ran under PowerShell 7 on a Mac (downloaded, verified and installed the Windows build; it can't run it), `install.sh` in an Ubuntu 24.04 container on a local file server; Creator, setup and Claude Code on this Mac. No real download over venue Wi-Fi, no Claude Code install, no Windows 5.1, no Gatekeeper. The real number comes from the install evening (plan §10.5). |
| M-3 | 0 | 0 of 4 | pass | Only the free GitHub accounts; the egress trap stayed empty through every Claude Code session and `creator setup`. |
| M-4 | 100 % | 1/1 | pass | All five members complete before the event (Noah too, before he was removed). |
| M-5 | 0 | 0 accepted of 27 | pass | Both probes refused (over quota: 429; after the close: 429 "event closed"). **Technicality:** refusals are not usage records, so the count of refused requests per team is not in the database (plan §11, finding 2). |
| M-6 | tracked | peak 28 % of 50 req/min | tracked | Per upstream: primary 14 requests, fallback 12 (1 failed over). One team for a few minutes says nothing about a real venue; the target is set after the real pilot. |
| M-7 | 0 | 0 of 1 | pass | Lamplight: $0.04 AI (usage records agree to the cent), $8.98 total against a $50 cap. |
| M-8 | 100 % | 1/1 | pass | **Technicality:** read as "every member who gave a GitHub username". Grace has none and isn't counted (plan §11, finding 1; requirement wording change still recommended). |
| M-9 | 100 % within 24 h | 1/1 | pass | Every close step due by +30 days finished within 24 h of its due time, in compressed time (the orchestrator's clock moved). The copy step's second run is judged from the audit log (plan §11, finding 3). |

## 2. Journey walk

Phase by phase, per persona. "Waited" means a real wait a person would notice.

| Phase | Persona | What happened | Waited / confused / wrong |
| --- | --- | --- | --- |
| Setup | Amal, Sam | Two keys stored encrypted, two upstreams with limits; capacity read from the pool. Event created with auto-approve **off** (runbook gate). | Nothing. |
| Registration | Lena | Team registered, four invites accepted. Noah joined by mistake (he belongs to another team). | Nothing. |
| Intake | all | Every intake complete; GitHub usernames checked on the fake GitHub; project summary written. | Nothing locally. On staging every builder's GitHub username stays unverified (no GitHub App, G-8), so the intake summary flags all three and the builders' checklist stops at "GitHub". |
| Approval | Sam | Intake summary showed 0 flagged; approved. Miro board copied at approval. | Nothing. |
| Environments | orchestrator, Lena | Namespace and team database (real database part), repository from the template, invitations accepted. Team page: builders 4/6 "next: creator"; Lena and Grace 2/3 with no next step (the third item, the first deploy, waits on a builder: by design). | Nothing. |
| Board | Grace | Opened the board, added a sticky note through the link with no Miro account. | Nothing locally; on staging the team page says Miro boards aren't switched on (G-21). |
| Creator install | Maya, Daniel | Installer (stand-in), `creator login` approved in the browser, `creator setup --yes` ("Your computer is ready."), first Claude Code reply: 4.4 s and 3.8 s (installer 1.3 s and 1.2 s of that). | Nothing. (Creator refuses any server but its built-in one, with no `--yes`: a staging Creator has to be built for staging, see P-6.) |
| Build night | Maya, Daniel | Real Claude Code turns writing files; Maya's design inspiration ("Mobbin screens for "prayer" (web, 6 results)") through the design gateway. | Nothing. |
| Incidents | all | See §3. | **Daniel waited 90 s with no message after he was signed out (P-1, fixed).** |
| Runbook gate | Sam | Took Noah off the team mid-event with `python -m pathcreators.domain.teams remove-member` ("Removed … their tokens are revoked"), audited as `team.member_removed`. No migration ran during the event. | Nothing; the command isn't in the event runbook yet (P-3). |
| Close | Sam, Lena | AI access closed; Maya's Claude Code then said "event closed … Your code is safe in your team repo." The close job, then archive, copy (Lena downloaded it), transfer to Lena after the 24 h notice, app removed at day 14, database dropped at day 30. Close report clean. | Nothing. |

## 3. Incidents

Times are from the post-fix run, injection to detection and detection to resolution (pre-fix in brackets where they differ). The runbook column says
which page was followed and whether it was right.

| Incident | Detect | Resolve | Noticed first by | Runbook step right? |
| --- | --- | --- | --- | --- |
| Upstream outage (primary's process stopped) | 2.7 s | 0.4 s | The gateway: it failed over on the first request; usage records show `primary:connect → fallback:ok`. Builders saw nothing. | [gateway-outage.md](../runbook/gateway-outage.md): right that managers do nothing for one provider. Not checked: the `upstream_unhealthy` alert to admins and on-call. A 4-request outage trips the breaker once, below the 3-failure alert threshold, so no alert fired (P-7). |
| Quota exhaustion (Sam set the request limit 3 above use) | 0.3 s | 0.4 s | Maya's Claude Code ("team quota reached … ask an organiser at the help desk"), and Sam's console alerts `quota_80` and `quota_100` (the harness's mailbox doesn't see the alert email, which `tests/db/test_alerts_demo.py` covers). | [support-playbook.md, AI budget used up](../runbook/support-playbook.md#ai-budget-used-up): **wrong**. It says per-team limits need the platform team's command and that the console screen "is a separate story (E12.S2, not merged)". E12.S2 is merged; Sam did it from the console (P-2). |
| Token sharing (Daniel's token from 4 other networks) | 2.6 s | 1.7 s (pre-fix: 92 s) | Sam's console: `token_many_networks`, 5 networks. | [support-playbook.md, A sign-in looks shared](../runbook/support-playbook.md#a-sign-in-looks-shared): right. Before the fix, "they can `creator login` again" hid that Daniel's Claude Code showed nothing for minutes (P-1). |
| Help request (Get help, and `creator doctor --send`) | 0.2 s | < 0.1 s | Sam's help inbox, with the team context; Maya saw hers resolved. | [support-playbook.md, help requests inbox](../runbook/support-playbook.md#the-help-requests-inbox): right. |
| Broken build (leaked token, then a version that can't start) | 1.0 s | 19 s | The workflow's secret scan (before the build); the team page showed Failed while the first version stayed live; the crashing version was rolled back ("A database migration failed, so the new version didn't start. Your previous version is still live."). | [support-playbook.md, Their app won't deploy](../runbook/support-playbook.md#their-app-wont-deploy): right; its "before the first real event" note still applies (real GitHub Actions, G-8, G-12). |

## 4. Fix list

Severity: **blocker** (the pilot with people can't run), **before launch**, **later**.

| ID | Finding | Severity | Owner | Decision |
| --- | --- | --- | --- | --- |
| P-1 | After an organiser signs a computer out (alerts panel, console, or the remove-member command), the builder's Claude Code shows **nothing for minutes**: the gateway answers 401, and Claude Code re-runs its apiKeyHelper and retries a 401 about ten times. Checked by experiment: 401 and 403 are retried even with `x-should-retry: false`; only a 429 with it is shown at once. | before launch | E15.S2 | **Shipped.** The gateway explains a token revoked for a reason the builder didn't choose (organiser, removal, team rejected or withdrawn, replaced by a newer sign-in) as a 429 policy denial with a plain message, like the close job's revocations; `creator logout`, unknown and disabled-account tokens stay 401. `tests/db/test_revoked_token_messages.py` (fails without the fix); the full pilot asserts the message arrives in under 30 s (it took 0.26 s, against 90 s with no answer before). |
| P-2 | The support playbook's "AI budget used up" still sends per-team limit changes to the platform team and says the console screen isn't merged. The console's quota action (E12.S2) is what Sam used. | before launch | orchestrator (runbook, E15.S1's zone) | **Deferred by agreement**: outside this story's zones. Proposed text: in step 2, "***of tokens*** or ***of requests***: in the console, the team's **Manage** → **AI quota**, set the new number, give a reason. It's audited and works within seconds." Delete the "Before the first real event" note under it. |
| P-3 | E14.S6's pilot runbook gate (auto-approve off, the remove-member command, no `084cb9b140ee` migration mid-event) isn't in the event runbook yet. The pilot followed it from the review. | before launch | orchestrator (runbook) | **Deferred by agreement**: copy the gate's three bullets into `docs/runbook/timeline.md` (event day) and the remove-member command into "Someone joins or leaves late". Also add to "A sign-in looks shared": "their Claude Code says *an organiser signed this computer out*" (true since P-1). |
| P-4 | `just release-device-matrix` fails on Apple-silicon Macs: building the amd64 PowerShell image for PSScriptAnalyzer crashes under emulation (exit 139), so the whole matrix stops before the Linux devices run. | later | E14.S4 (cli/release) | **Deferred by agreement**: not part of the journey. Build that image for the host's architecture, or skip the 5.1 analysis with a warning when it can't build. The Linux one-liner works (timed by `tests/pilot/time_installers.sh`). |
| P-5 | Local staging (k3d) on a machine whose Docker disk is over ~90 % full goes into kubelet disk pressure and evicts the gateway; the deploy demo then fails with "the Gateway never served the address". | later | scripts/local-staging (E01.S2) | **Deferred by agreement**: `scripts/local-staging.sh` could pass `--k3s-arg "--kubelet-arg=eviction-hard=…"` or warn when Docker's disk is nearly full. Worked around for this run (harness.md §5.1). |
| P-6 | Testing against a real server needs a Creator built with that server's address (`DefaultServer` / `AllowedServers`): a dev build asks before using another server and has no `--yes` for it (R-03, by design). | go-live | release (G-26) | **Defer**: the release pipeline needs a staging build target, so the real pilot's install evening can use staging. Not a product bug. |
| P-7 | Not shown in the pilot: the `upstream_unhealthy` alert reaching admins and on-call in a sustained outage. A short outage is absorbed by failover (one breaker failure, threshold 3). | later | E12.S3 / observability | **Defer**: covered by `tests/db/test_alerts_demo.py`; check it on staging with Alertmanager receivers (G-10) before the real pilot. |
| P-8 | Requirement wording (from plan §11): M-8 "all members" vs participants without GitHub; refusals aren't per-team usage records (M-5); a requeued close step keeps its first `due_at` (M-9). | later | plan owner | **Defer**: requirement change recommended for M-8; the other two are reporting refinements, not pilot blockers. |
| P-9 | Staging findings outside this story: team web addresses on DOKS (another agent is fixing it); `PATHCREATORS_TEAM_CLOSE_DUMP_DIR` unset on staging, so the close copy fails there (G-32); Miro off (G-21); GitHub unverified (G-8). | go-live | DO staging owner | **Defer**: already listed in `staging-on-digitalocean.md` "Open problems" and go-live. |
| P-10 | Claude Code 2.1.332 loads MCP tools on demand (ToolSearch). The scripted model can't play that, so the pilot turns it off (`ENABLE_TOOL_SEARCH=false`); with a real model `/inspire` depends on the model finding `search_screens`. | before launch | E10 / R-53 | **Defer**: part of R-53's manual run with a real model on the release candidate. |

## 5. Exit criteria (plan §7)

| # | Criterion | Met? |
| --- | --- | --- |
| 1 | Every phase completed for every persona, no failed step unexplained | **Yes** locally (no failed steps). On staging every phase it can run completed with no failed step; repository, deploy, outage, token sharing and the close-policy timers can't run there (§6) |
| 2 | M-1, M-3, M-4, M-5, M-7, M-8, M-9 meet target; M-2 ≤ 10 min on stand-ins; M-6 recorded | **Yes**, with the technicalities in §1 (M-2 stand-ins, M-8 reading) |
| 3 | All five incidents injected, detected by the expected observer, resolved, with times | **Yes, with one gap**: the outage's on-call alert (P-7) wasn't observed; everything else was detected by the observer the plan names |
| 4 | E11.S3 and E14.S6 findings affecting the journey fixed or deferred; runbook followed per incident, gaps noted | **Yes**: E14.S6 dispositions are final on main and its runbook gate was followed (§2); E11.S3's only open items are the VoiceOver pass (F-10, F-12), a go-live check; runbook gaps are P-2, P-3 |
| 5 | Everything the run started is gone | **Yes** locally: the k3d cluster `pc-e15s2` and its registry deleted, every process and container stopped, temporary folders removed. On staging, the test data stays as the smoke runs' does (events "Pilot Build Night 1130…", one team each, their namespaces and team databases); AI access is closed on both, and they go with the close policy or the teardown |
| 6 | Retro held, fix list agreed | **Yes** (this file); deferrals need the orchestrator's agreement, given for non-blocking items |

## 6. DigitalOcean staging

Run `pilot-20261130-093159-do-staging`, through the public endpoint with the new hostnames
(`staging.pathcreators.estephanbe.com`, gateway `gateway.staging.pathcreators.estephanbe.com`;
the old `157-245-20-90.sslip.io` no longer completed TLS). Only the app was used: an event, a
team, four members (sign-in and invites read from the in-cluster Mailpit, port-forwarded), their
intakes, approval, the environment, two builders with a staging build of Creator and the real
Claude Code through the public gateway to staging's mock upstream, a quota drill from the
console, two help requests, closing AI access. The managers are the staging smoke accounts,
which already hold their roles: no role was granted, nothing in the cluster changed. The metrics
come from the same collectors, read-only inside the API pod.

| Metric | Staging | Why it differs from the local run |
| --- | --- | --- |
| M-1 | pass, 2/2 | |
| M-2 | pass, slowest 14 s | No installer (Creator built here); sign-in, setup and a first reply over the internet |
| M-3, M-4, M-5, M-7 | pass | M-5: 9 requests, both probes refused |
| M-6 | tracked, 0 % | Staging's mock upstream has no declared limits (capacity source: settings) |
| M-8 | **FAIL**, 0/1 | No GitHub org on staging (G-8): no repository was created, on purpose (cloning it would reach github.com) |
| M-9 | not yet | The close-policy timers run on real time there (and the copy step needs G-32) |

Staging also showed: the environment built **including the team's web address** (the DOKS
listener problem didn't recur in this run); GitHub usernames stay unverified, so the intake
summary flags all three builders and their checklist stops at "GitHub"; Miro says "not switched
on"; sign-in emails for the shared smoke accounts hit the 5-per-address-per-hour limit from one
machine (by design, R-14), so the driver keeps its sessions between runs. The P-1 fix is not on
staging yet (it runs an earlier image).

## 7. What the pilot with real people still needs

The simulation can't stand in for these; each is a go-live item before E15.S3:

- **People:** a recruited team of 3–5 with the persona mix, consent, observers (plan §10).
- **Real devices for M-2:** Windows (PowerShell 5.1 and 7) and macOS laptops, a signed Creator
  release built for the pilot's server (G-26, G-29, G-31, P-6), and Claude Code installed from
  scratch over the venue's network.
- **Real accounts:** GitHub org and App (G-8, G-8b, G-8c) for repositories, invites and deploys;
  real email (G-5, G-30); Anthropic keys with a spend limit (G-23, G-25, G-27); Mobbin (G-20)
  and Miro (G-21).
- **Staging fixes:** team web addresses on DOKS, the close copies' folder (G-32), alert receivers
  (G-10, P-7).
- **The runbook updates P-2 and P-3**, and E11.S3's VoiceOver pass.
- **M-9 on a real clock:** collect again at close + 25 h, + 15 days and + 31 days with `--as-of`.
