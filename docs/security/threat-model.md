# PathCreators threat model and security review

**Story:** E14.S1.T1 · **Delivers:** NFR-01 … NFR-04 · **Reviewed at:** commit `fa88801` (main, 2026-11-29); E10.S2's team-context tools added at `73aa714` (2026-11-30) · **Isolation suite:** `just isolation` ([§7](#7-isolation-suite-nfr-02))

This page covers the gateways, the installer and Creator, the GitHub App, the cluster and the databases. For each one it gives:

- the threats, grouped by STRIDE: **S**poofing, **T**ampering, **R**epudiation, **I**nformation disclosure, **D**enial of service, **E**levation of privilege;
- the mitigation in the code, with a file reference;
- the go-live item in [`docs/ops/go-live.md`](../ops/go-live.md) the mitigation depends on, where there is one;
- what is left over.

We read the code to check every mitigation, not the READMEs. Findings are in [§2](#2-findings), most severe first. Where we could prove a finding against the running code, it has a strict `xfail` test that turns green once it is fixed.

All `backend/…` paths are relative to `backend/src/pathcreators/` unless they start with `backend/tests`.

## 1. System, assets and trust boundaries

**Actors**
- builder (a participant with Claude Code)
- team leader
- event manager (scoped to one event)
- admin
- FaithTech operator (holds the cloud and GitHub org accounts)
- outsider on the internet
- someone on the venue network
- a malicious or careless team. This is the main adversary for NFR-02: a team that owns a namespace, a database, a repository and builder tokens and turns them against another team or against the platform.

**Assets** (most valuable first)
1. Organisation credentials (NFR-01):
   - Claude, cloud-provider and Mobbin upstream keys;
   - the GitHub App private key;
   - `credentials_master_key`;
   - the teams-database admin URL (`doadmin`);
   - the session and magic-link secrets;
   - the release signing key.
2. Other teams' code, data and app traffic (NFR-02).
3. FaithTech's money: AI and design capacity, per-team quotas and the event spend cap.
4. Builders' devices and the builder tokens on them (NFR-01, NFR-03).
5. Personal data: intake answers, GitHub logins, emails (NFR-11).
6. Close-policy database copies.

**Trust boundaries**

| # | Boundary | Crossed by |
| --- | --- | --- |
| B1 | Internet → Envoy Gateway (TLS 1.2+, HTTP only redirects, `infra/terraform/modules/cluster-addons/charts/platform-gateway/templates/policies.yaml:1-42`) | browsers, Creator, Claude Code, GitHub webhooks and OIDC |
| B2 | Envoy → platform pods in `pathcreators-system` (ingress from Envoy only, `infra/helm/pathcreators/templates/networkpolicy.yaml:20-44`) | API, AI gateway, design gateway, web |
| B3 | Team namespace → anything else (default-deny NetworkPolicy, `backend/…/integrations/kubernetes/team_namespace.py:269-344`) | team app pods |
| B4 | Platform → upstream vendors (Anthropic, Bedrock, Vertex, Mobbin, GitHub, Miro) | gateway and worker |
| B5 | Builder device → PathCreators (installer, Creator, Claude Code helpers) | device flow, builder token |
| B6 | Team repository / GitHub Actions → cluster (`PC_KUBECONFIG`) and → API (OIDC deploy report) | team CI |
| B7 | Worker → teams Postgres (admin) and Kubernetes API (orchestrator ServiceAccount) | orchestrator |

## 2. Findings

None is critical: we found no path that lets one team read or change another team's data, repository, namespace or quota with only its own access. Every web endpoint, builder-token endpoint, gateway route, repository and namespace we probed refuses cross-team access, and [§7](#7-isolation-suite-nfr-02) proves it with tests.

The findings below make a team's or the platform's blast radius larger than it needs to be. Severity is for an event-scale deployment on DigitalOcean after the go-live list is done. "Proven" means a test in the isolation suite shows it.

| ID | Severity | Where | What | Suggested fix | Status |
| --- | --- | --- | --- | --- | --- |
| **F-01** | **Medium-high** | `infra/helm/pathcreators/values.yaml:41-42` (no `podKeys` on `pathcreators-app`); `infra/helm/pathcreators/templates/_helpers.tpl:57-71`; `scripts/k8s_secrets.py:1-9` | Every key in `pathcreators-app` is mounted into the API, the **internet-facing AI and design gateway** and the worker. That includes `github_app_private_key` (org-wide Administration write), `credentials_master_key` and `_previous` (decrypt every stored upstream key and every close copy), `session_secret` and `magic_link_secret` (forge sign-ins), plus `github_webhook_secret`, `smtp_password`, `miro_access_token` and `mobbin_api_key`. One file-read or RCE bug in the gateway exposes all of them. | Give each component only the keys it reads. The gateway needs `builder_token_pepper`, `credentials_master_key` and `mobbin_api_key`. The GitHub App keys, the session and magic-link secrets, SMTP and Miro go to the API and the worker only. Mirror the `podKeys` pattern `pathcreators-infra` already uses. | **Being fixed** on `chore/security-batch-1` |
| **F-02** | **Medium** | `backend/…/gateway/quota/service.py:245` (`consume = route != COUNT_TOKENS`); `backend/…/gateway/quota/store.py:357` (`if not consume then return 'ok'` before the rate and concurrency checks); `backend/…/gateway/providers/pool.py:367-373` | `count_tokens` skips the team's rate limit and concurrency cap but still goes to the **shared** upstream pool. An upstream 429 trips that key's circuit for every team, with cooldowns up to 8×. One builder looping `count_tokens` can push every team onto "capacity busy". | Give `count_tokens` its own per-team bucket and concurrency, and don't trip the shared circuit on a `count_tokens` 429 (or track health per route). | **Being fixed** on `chore/security-batch-1`; proven by `test_cross_team_tokens.py::test_count_tokens_is_rate_limited_per_team` (strict xfail), which turns green with the fix |
| **F-03** | **Medium** | `backend/…/team_repos/sync.py:479-491` (72 h ServiceAccount token written as repo secret `PC_KUBECONFIG`, renewed); `backend/…/team_repos/subscribers.py:77` (leaving only syncs collaborators); `templates/team-repo/.github/workflows/deploy.yml:51,60` | Team members who leave keep deploy access to the team's namespace. Any branch's workflow can read `PC_KUBECONFIG`, and the renewal job keeps it valid. A member who leaves or is removed, and copied it first (or planted a workflow that sends it out), can still deploy into the team's namespace. It never reaches another team's namespace (proven, see §7). | On `member_left`, `member_removed` or an account change, recreate the `deploy` ServiceAccount, which invalidates its tokens, and write a fresh secret. Put `PC_KUBECONFIG` in a GitHub Environment limited to `main`, or replace it with an OIDC-to-short-lived-token exchange (the OIDC verifier already exists, `backend/…/deployments/oidc.py`). | **Being fixed** on security batch 2 |
| **F-04** | **Medium** | `cli/cmd/config.go:99-104`; `cli/internal/setup/steps/gateway.go:47-53`; `cli/internal/setup/steps/design_mcp.go:392-396` | `creator config gateway <url>` skips the domain check that the server-given address gets (`gateway.go:141-163`). Setup then writes that address as `ANTHROPIC_BASE_URL`, with `creator token` as the key helper. A phishing message ("AI slow? run `creator config gateway https://…`") hands every request and the builder token to a relay. The only defence is a warning line. | In release builds, allow overrides to loopback addresses only, or apply `checkGateway`'s same-domain rule. | **Being fixed** on `chore/security-batch-1` |
| **F-05** | **Medium** | `cli/cmd/login.go:103-107`; `cli/cmd/config.go:48-60`; `cli/internal/setup/steps/repo_api.go:196-226` | `creator login --server <url>` saves a new server without warning. The old token is keyed per server and isn't sent (`cli/internal/signin/signin.go:339-358`). But the new server becomes the AI gateway, sees every prompt, and chooses which github.com repository setup clones, so it can ship hostile `.claude` hooks. | When the server differs from the one built into the release, show it and ask for confirmation. Refuse non-default servers in release builds unless a flag is given. | **Being fixed** on `chore/security-batch-1` |
| **F-06** | **Medium** (only after the worker is compromised) | `backend/…/integrations/kubernetes/team_namespace.py:598-636` (scope policy); `:881-882` (bind on `team-deploy`) | The orchestrator scope policy only requires the team label. It doesn't pin `pod-security.kubernetes.io/enforce=restricted`, and it doesn't limit RoleBinding subjects. A compromised worker could relabel a team namespace `privileged`, bind `team-deploy` to itself and run a hostPath pod on a teams node, reaching every team's pods on that node. | Require `enforce=restricted` on team namespaces in the scope policy (and in a namespace policy for everyone). Allow RoleBinding subjects only to be that namespace's `deploy` ServiceAccount or the orchestrator's. | **Being fixed** on security batch 2 |
| **F-07** | **Medium** (needs verification) | `backend/…/integrations/github/client.py:463-471`; `backend/…/team_repos/sync.py:297-306` | An existing private repository made from the template is adopted. Collaborators who were already on it are never pruned, because sync only manages the rows it created. An org member, or a second environment sharing the org, who pre-creates `<org>/<name>` keeps admin and reads the `PC_KUBECONFIG` written into it. | Adopt only repositories this App created for this team (check the id from an earlier attempt). On adoption, remove untracked collaborators. Use one org per environment (G-8). | **Being fixed** on security batch 2 |
| **F-08** | **Low-medium** | `backend/…/integrations/teams_database/admin.py:273` | The 100 % size state sets `default_transaction_read_only` **as a database default**, so any session can run `SET default_transaction_read_only = off` or `BEGIN READ WRITE` and keep writing. A team can therefore grow the **shared** teams server until the 120 % hard stop (connection limit 0). Role-level settings (`statement_timeout`, `admin.py:228-232`) can also be reset with `ALTER ROLE … RESET`. | Enforce read-only with privileges instead of a default: revoke `INSERT/UPDATE/CREATE` from the team role, or switch the role to a read-only twin. Re-apply role settings in `enforce_size`. | **Being fixed** on `chore/security-batch-1` |
| **F-09** | **Low** | `backend/…/integrations/kubernetes/team_namespace.py:550-560` | The pods policy refuses `automountServiceAccountToken: true` but not a projected `serviceAccountToken` volume, so a team pod can hold a Kubernetes API token for `default`/`deploy`. It grants nothing new, since the team already has `deploy` via `PC_KUBECONFIG`, and on local staging the API is private. On DigitalOcean, though, the public API endpoint is reachable from team pods until G-9/G-11 add its `/32` to `team_namespace_internet_except`. | Refuse `projected.sources[].serviceAccountToken` in the pods policy. | **Being fixed** on security batch 2; proven by `test_cross_cluster_k8s.py::test_a_team_pod_cant_mount_an_api_token_by_projection` (strict xfail), which turns green with the fix |
| **F-10** | **Low** | `backend/…/security/device/lookup.py:74-103`; `backend/…/security/device/subscribers.py:32-55` | A builder token is revoked by an outbox subscriber after a member is removed or a team is withdrawn or rejected. It isn't checked against membership on use. If the outbox lags, a removed member's token still works on the gateways and `/api/creator/*` for their **old** team. Single-token revocation (logout, the retired oldest token) also publishes no invalidation, so other replicas keep accepting it for up to the 10 s cache. | Join `memberships` (builder flag, approved team) in `check_token`, or revoke in the same transaction. Publish a `token` invalidation scope. | Open |
| **F-11** | **Low** | `backend/…/domain/pricing/prices.py:96-128`; `backend/…/gateway/providers/headers.py:17-33` | Cost counts four token fields at list price. Server-tool fees (web search and fetch, code execution), the 1-hour cache-write premium and long-context premiums aren't charged, because `anthropic-beta` and the body pass through. A team can stay "under budget" while the org bill grows (NFR-13). A request dropped before streaming starts is also charged $0 (`backend/…/gateway/proxy/service.py:338-346`, needs verification). | Price `usage.server_tool_use` and the cache-TTL breakdown, or allowlist the betas and tools. Charge the reservation when a request is abandoned. | Open; re-check against current pricing (G-27) |
| **F-12** | **Low** | `backend/…/api/github_webhook.py:201-208`; `backend/…/team_repos/webhooks.py:119-121` | Idempotency keys on `X-GitHub-Delivery`, which isn't covered by the HMAC. A captured signed `member removed` body replayed with a new GUID while a row is `REMOVING` deletes the row. If the GitHub removal then fails, nothing retries it. | Dedupe on a hash of the signed body. Keep the row until the sync confirms the removal. | Open |
| **F-13** | **Low** | device flow: `backend/…/security/device/router.py:270,462`; `frontend` device page | Device-code phishing at the venue: everyone shares one network, so the "same network" hint never fires, and the approval link pre-fills the code. A builder can be talked into approving an attacker's sign-in. The "I started this myself" box is the only barrier. | Make the builder type the code (RFC 8628 §5.4), email each new device sign-in, and list devices with a revoke button on the team page. | Open (design) |
| **F-14** | **Low** | `infra/terraform/modules/do-databases/outputs.tf:19`; `infra/terraform/modules/do-platform-cluster/main.tf:14` | The platform DB URL uses `sslmode=require`, so the server certificate isn't verified. A man-in-the-middle inside the VPC is possible. | Use `verify-full` with the DigitalOcean CA, as team apps already do. | Open |
| **F-15** | **Low** | NFR-04: `backend/…/alerts/sightings.py:65,316-321`, `backend/…/alerts/rules.py:25` | "One token from many networks" is recorded for `/v1/messages*` only, not `/design/mcp`. It flags but never suspends. Sharing a token behind one venue NAT can't be seen. | Record design-gateway sightings too. Offer auto-suspend as an event setting. | **Being fixed** on `chore/security-batch-1` |
| **F-16** | **Low** | `backend/…/api/team_close.py:110-111` | The close-copy download token is in the URL path, so Envoy and Sentry may log it. It is bound to one user, works once and expires in 10 min (`backend/…/team_close/service.py:498-527`). | Scrub `/api/team-close/downloads/*` from access logs and Sentry, or move the token into a POST body. | Open |
| **F-17** | **Low** | `cli/release/install.ps1:76-93,169`; `cli/cmd/uninstall.go:202-206` | NFR-03 "fully reversible" isn't met on Windows: uninstall leaves the user `PATH` entry, the install folder and `creator.exe.old`. The installers' "Undo" text (`install.sh:17`, `install.ps1:17-18`) names only `creator logout`, not `creator uninstall`. | Remove the `PATH` entry and the folder in `creator uninstall` (Windows). Point the installers' text at `creator uninstall`. | Open |
| **F-18** | **Low** | `cli/internal/release/release.go:46`; `cli/internal/release/semver.go` (`Older`) | One RSA key signs both Creator and the plugin, with no rotation or revocation list. Downgrade protection does nothing when either version isn't semver. If `creator_release_version` is unset, fresh installs can be rolled back to an older signed release (`backend/…/security/device/downloads.py:146-147,205-212`). | Plan a key rollover: embed the next public key, keep a revocation list in the signed channel. Refuse versions that aren't semver. Always pin `PATHCREATORS_CREATOR_RELEASE_VERSION` in production (G-26). | Open |
| **F-19** | **Low** (latent) | `backend/…/design_gateway/server.py:252-259` | The hosted MCP endpoint keeps each request's access grant or denial in `scope["state"]`, which is the app's lifespan state, and never clears the denial. uvicorn gives every request its own copy of that dict (the ASGI spec asks for this), so production is safe today. A server or middleware that shares the dict instead (`asgi_lifespan` does, in tests) hands team A's denial to team B's later calls, so B is told its access is paused. A grant could leak the same way. | Keep per-request auth in a scope key of its own or a `ContextVar`, never in the lifespan state, and set both values on every request. | **Fixed** (`chore/e10s2-demo-isolation`): the grant or denial lives in the request's own scope keys, reset on every request. Guarded by `test_cross_team_context.py::test_a_denial_for_one_team_never_reaches_another` and `design_gateway/test_request_isolation.py`. |

**Needs verification on real infrastructure** (we can't verify these locally):
- whether GHCR honours the repository scope of the `ghcr-pull` installation token (`backend/…/team_repos/registry.py:57-59`). If it doesn't, team A's pods could pull team B's images. This is G-8c.
- whether Claude Code lets a cloned project's `.claude/settings.json` `env.ANTHROPIC_BASE_URL` override the user settings Creator writes, outside `creator` sessions (`cli/internal/setup/steps/claude_settings.go:21-22`). If it does, a hostile repository can redirect the builder token in plain `claude`.
- GHCR package-name squatting between teams (the template's `GITHUB_TOKEN` has `packages: write`).
- whether the orchestrator role may server-side-apply the `ghcr-pull` Secret on renewal (`backend/…/integrations/kubernetes/team_namespace.py:810-816` lists only `team-db`). This is an availability concern.

## 3. Gateways

### 3.1 AI gateway (`backend/…/gateway/`)

| STRIDE | Threat | Mitigation in code | Go-live | Residual |
| --- | --- | --- | --- | --- |
| S | Forged or guessed builder token | 256-bit tokens (`security/device/tokens.py:31`). Only a peppered HMAC is stored (`tokens.py:60-65`). Lookup by hash, then `hmac.compare_digest` (`security/device/lookup.py:79-93`). Revoked, disabled and outside-window tokens are refused (`lookup.py:95-102`). The gateway refuses to start without a pepper or DB in staging and production (`gateway/app.py:184-200`). | G-26 `builder_token_pepper` | F-10 |
| S/T | A builds as team B: a header, body field, query or `metadata.user_id` naming B | Team, builder and event come only from the token's row (`lookup.py:319-322`, `gateway/access/pipeline.py:365-377`). The pipeline order is token → builder → team → window → quota (`pipeline.py:384-407`). | — | **Proven**: §7 |
| T | Parser differential or model-name tricks | Duplicate JSON keys and NaN are refused (`gateway/proxy/body.py:52-71`). Model ids are validated before routing (`gateway/proxy/service.py:276`, `domain/upstreams/spec.py:46-54`). | — | — |
| I | Org upstream key leaks to the client, or the client's key or host reaches an upstream | Outbound headers allowlisted (`anthropic-*`, `x-claude-code-*`, `content-type`); client `authorization`, `x-api-key` and `host` are dropped. Inbound allowlisted (`gateway/providers/headers.py:17-33`). The pool key overwrites the client's (`gateway/providers/anthropic.py:64`). Only the `beta` query parameter is forwarded (`anthropic.py:30-39`). No redirects (`gateway/app.py:224`). Upstream hosts are allowlisted and https-only (`gateway/providers/settings.py:15-30`, `gateway/providers/pool.py:179-188`). Keys use AES-256-GCM per value, bound to id and version (`security/credentials/crypto.py:92-157`). Sentry drops credential headers (`gateway/proxy/privacy.py:28-42`). | G-25 `credentials_master_key` | F-01 (key at rest in pods). Raw upstream 4xx bodies are passed through (`gateway/providers/pool.py:388-389`): no key, but possibly org account text. |
| I | Content logged (GW-10, NFR-11) | Metadata-only usage records; tested by `backend/tests/gateway/test_no_content_logging.py` | — | — |
| D | One team exhausts shared capacity | Atomic per-team Lua admission covers budget, reservations, concurrency and a token bucket (`gateway/quota/store.py:327-379`). Fails closed when Redis is down in deployed environments (`gateway/quota/service.py:250-259`, `gateway/app.py:350`). | G-27 limits | **F-02**. Rate limits are per team, not per builder. |
| D | A suspended or closed team keeps going on another replica | Suspensions and closes are broadcast on Redis pub/sub, with caches dropped on resubscribe (`gateway/access/invalidation.py:207-226`). Caches last at most 10 s. | — | F-10 (single tokens) |
| R | Who used what | Usage record per request with token, builder, team and event (`gateway/proxy/usage.py`); audit log for admin actions | — | — |
| — | NFR-04 TLS only | Edge only: HTTP is redirected and TLS 1.2+ is required (`platform-gateway/templates/policies.yaml:1-42`). Creator refuses `http://` except loopback (`cli/internal/config/config.go:239-251`). HSTS is set at the edge (`infra/helm/pathcreators/templates/httproutes.yaml:69-74`). | G-3 | — |
| — | NFR-04 anomaly flagging | `token_many_networks` (4+ networks in 10 min) on AI routes (`alerts/rules.py:25`). The client IP comes from uvicorn `--proxy-headers` trusting the pod CIDR only (`backend/docker/entrypoint.sh:36`). Team pods can't reach gateway pods (proven, §7), so they can't spoof `X-Forwarded-For` from inside. | G-6 `PATHCREATORS_TRUSTED_PROXY_CIDRS` | F-15 |

### 3.2 Design MCP gateway (`/design/mcp`, `backend/…/design_gateway/`)

| STRIDE | Threat | Mitigation | Go-live | Residual |
| --- | --- | --- | --- | --- |
| S | MCP session hijack, or an unauthenticated tool call | Stateless server: there is no `Mcp-Session-Id` to steal. Every HTTP request is authorised by the shared access steps (`design_gateway/server.py:233-249`). Tools refuse without a grant (`server.py:175-181`). | — | **Proven**: no token, an unknown token and a spoofed session id all get 401 (§7) |
| T/E | Searches charged to another team | Redis keys are built from the token-derived team UUID only (`design_gateway/limits.py:159-162`). Per-team and org-wide limits (`limits.py:99-125`). | G-20 org rate below Mobbin's | **Proven**: §7 |
| I | SSRF through image fetches | https only, `mobbin_image_hosts` allowlist, no auth header, size cap. The URLs come from Mobbin, not the builder (`integrations/mobbin/client.py:199-215,263-279`). | G-20 `mobbin_image_hosts` | — |
| I | Design usage of another team | `/api/design-usage/teams/{id}` checks membership or the manager of that event (`api/design_usage.py:59-64`) | — | **Proven**: §7 |
| S/E | Team-page inspiration search (E10.S3) spends another team's searches | The API builds a "member pass" itself, after checking the web session, from the session, the person and the team in the URL. It is never sent to or read from the browser. The pass runs through the gateway's own steps, and the membership is looked up uncached on every request (`inspiration/access.py:1-20,66-90`). | — | **Proven**: 404 for another team's member (§7) |
| I/E | PathCreators MCP tools (E10.S2: `team_profile`, `app_url`, `deploy_status`, `app_logs`) answer about another team, or logs cross namespaces | Every tool answers for `grant.team_id`, the token's own team, and takes no team, repository, namespace or run argument (`team_context/gateway_mcp.py:275-305`). Logs are read as the team namespace's own `deploy` ServiceAccount, so Kubernetes refuses any other namespace (`integrations/kubernetes/logs.py:42,128-170`). Build output is fetched only for the team's own latest deploy, recorded from GitHub-signed claims. Text is redacted and fenced as untrusted (`team_context/redact.py`). `/api/team-context/teams/{id}` checks membership first (`api/team_context.py:51-60`). | — | **Proven**: §7; F-19 |
| D | Mobbin limit exhausted by one team | Team limit is 10/min; org limit stays below Mobbin's 60/min (G-20). Fails closed without Redis (`design_gateway/service.py:231-240`). | G-20 | F-15 (no anomaly sightings) |

### 3.3 Builder tokens and the device flow (`backend/…/security/device/`)

| STRIDE | Threat | Mitigation | Residual |
| --- | --- | --- | --- |
| S | Brute-force a user code; poll someone else's | Rate limits on start (per IP), poll (per IP) and lookup (per user and IP) (`security/device/router.py:247,284,419-428`). 256-bit device codes, stored hashed. The user code travels in the URL fragment (`router.py:269-270`). | — |
| S | Approve for a team you're not on | Approval is bound to the signed-in user and one of their approved builder teams (`router.py:477-489`). Re-checked when the token is collected (`security/device/service.py:360-372`). CSRF on approve and deny (`security/auth/dependencies.py:58-98`). | **Proven**: tokens are tied to builder, team and event (§7) |
| S | Victim approves an attacker's code | Different-network warning plus an "I started this myself" box | **F-13** |
| E | Token outlives membership or the event | Expiry follows the event window within a hard cap. Revoked on removal, withdrawal or rejection (outbox). | F-10 |
| D | Unlimited devices per builder | Retires the oldest beyond the per-builder limit; race-safe (`backend/tests/db/test_device_flow.py::test_the_per_builder_limit_holds_when_sign_ins_finish_at_once`) | — |

## 4. Installer and Creator (`cli/`, `cli/release/`)

| STRIDE | Threat | Mitigation | Go-live | Residual |
| --- | --- | --- | --- | --- |
| T | Network or mirror swaps the installer's binary | `SHA256SUMS` must be signed by the key written into the script, and the signed version must equal the served one. The binary hash is checked. http downloads and http redirects are refused except loopback. Atomic move. (`cli/release/install.sh:56-78,132-144`; the same in `install.ps1:48-74,127-150`) | G-26, G-31 signing key | The script's trust key comes from the same server (`security/device/downloads.py:242-248`): publish the fingerprint out of band. |
| T | Malicious update or downgrade | A release binary refuses updates without its built-in key, never the server's (`cli/internal/release/release.go:233-244`). RSA ≥ 3072 (`:49,91`). No redirects (`:182-189`). No downgrades (`cli/internal/update/update.go:109-111`). The signed version must match (`:123-125`). The new binary is run with `--version` before the atomic rename (`:171-178`). `pipeline.sh:129` fails a build without the key. | G-29 | F-18 |
| T | Malicious plugin bundle | Signed. The server pins the checksum. Extraction rejects `..`, links and non-regular files, with a size cap (`cli/internal/launch/plugin.go:202-212,305-343`). No plugin downgrade unless the event pins it (`:179-189`). | G-29 | — |
| T | Path traversal on download endpoints | Strict file-name pattern, and the file must be listed in `SHA256SUMS` (`security/device/downloads.py:84-89`, `creator_session/plugins.py:65-71`) | — | — |
| I | Builder token on disk, in argv, in shell history or in logs | Keychain first; the file fallback is 0600 in a 0700 folder (`cli/internal/keychain/keychain.go:137-156,369-390`). The token is never in argv or Claude settings (`cli/internal/launch/launch.go:42-80`). `creator mcp-headers` only serves the design URL that setup registered (`cli/cmd/mcp_headers.go:96-109`). `doctor --send` scrubs the token and secret-shaped strings (`cli/cmd/doctor_scrub.go:81-110`), and the server scrubs again (`help/`). | — | Plaintext 0600 file on headless Linux and WSL (low). |
| S | Phishing setup command points Creator at an attacker | The sign-in URL must share scheme and host with the server (`cli/cmd/signin_common.go:74-89`). The server-given gateway must be on the server's domain (`cli/internal/setup/steps/gateway.go:141-163`). Tokens are keyed per server. | — | **F-04**, **F-05** |
| R/— | "Does only what it lists, fully reversible" (NFR-03, INS-07) | `creator uninstall` revokes the token server-side (`cli/cmd/uninstall.go:138-144`) and restores Claude settings (`cli/internal/setup/steps/claude_settings.go:380-405`). | G-22 (optional code signing) | **F-17**. Claude Code's own install (`claude_install.go:38-42`) is outside Creator's signature chain. `install.sh:51` says "nothing else changes" and then signs in, which writes to the keychain. |
| E | A teammate plants prompt injection | Team name and summary are quoted into teammates' context (`cli/internal/launch/hooks.go`) | — | Low: quoted, not filtered. |

## 5. GitHub App, team repositories and deploys

| STRIDE | Threat | Mitigation | Go-live | Residual |
| --- | --- | --- | --- | --- |
| S | Forged webhook | HMAC-SHA256 over the raw body before parsing, constant-time (`integrations/github/webhooks.py:58-62`). 503 without a secret, 401 on a bad signature (`api/github_webhook.py:190-200`). 1 MB cap (`:233-251`). | G-8 `github_webhook_secret` | F-12 |
| S | Login takeover after a rename | People are tracked by numeric GitHub id and logins re-resolved before each change (`team_repos/sync.py:658-661,796-806`). Webhooks match on `repo_id` and `user_id` (`team_repos/webhooks.py:80-106`). | — | "Verified" means the account exists, not that the person owns it (`domain/intake/github.py:38-42`). |
| E/I | Team A gets into team B's repository | Collaborators come only from each team's own member list. Push permission, never admin. Repos are private, and an existing public one is refused (`team_repos/sync.py:276-303`). The team-repository API answers 404 to non-members, and only the leader creates (`team_repos/service.py:137-150,299-302`). | G-8 | **Proven**: clone, push, REST and the PathCreators API all refused (§7); F-07 |
| E | Team A's workflow deploys into B's namespace | `PC_KUBECONFIG` holds a `deploy` token for the team's own namespace only. The deploy role has no secrets, exec, RBAC, routes or policies (`integrations/kubernetes/team_namespace.py:418-437`). | G-11 | **Proven** (§7); F-03 |
| S/T | Fake deploy report for another team | GitHub OIDC: RS256 with `kid` (`deployments/oidc.py:186`); iss, aud, exp and iat (`:191-199`); `main` only (`:207`); own `deploy.yml@main` (`:209-211`); bound to the immutable `repository_id` and the org (`deployments/service.py:69-81`); single-use `jti` (`:83-94`). | G-12 outbound to `token.actions.githubusercontent.com`; `PATHCREATORS_GITHUB_ORG` must be set, or the org check is skipped (`deployments/service.py:69`) | **Proven** (§7) |
| E | Pull secret opens other teams' images | Installation token scoped to one repo with `packages: read` (`integrations/github/client.py:610-617`) | G-8c (confirm GHCR honours it) | Needs verification |
| E | App key compromise means org admin | The key is held by API and worker. The App has Administration write (needed for archive and transfer at close, G-32). | G-8 one App per environment | F-01 widens who holds it |
| I | Repo transferred to the wrong person at close | Leader only; the member is emailed; cancel window (`team_close/service.py:382-404`) | G-32 | "Verified" is existence only. |

## 6. Cluster and databases

### 6.1 Namespaces, network policy, quotas, admission, RBAC

| STRIDE | Threat | Mitigation | Go-live | Residual |
| --- | --- | --- | --- | --- |
| I/E | Team pod reaches another team, the platform, the API server, kubelet or cloud metadata | Default-deny. Ingress only from Envoy proxies. Egress: DNS, the teams DB on its port, internet 80/443 except RFC 1918, CGNAT and link-local (`team_namespace.py:66-72,269-344`). Selectors use the immutable `kubernetes.io/metadata.name`. | **G-9 / G-11**: add the DOKS API `/32` to `team_namespace_internet_except`; set `control_plane_allowed_cidrs` (otherwise the API is open to the internet, `infra/terraform/modules/do-kubernetes/main.tf:30-36`) | **Proven** both directions, against every live platform and add-on Service (§7); F-09 |
| E | Privileged or host pods; pods on platform nodes | PSS `restricted` (`team_namespace.py:211`). Teams pool nodeSelector forced and no automount (`:537-560`). The teams pool is tainted (`infra/terraform/modules/do-kubernetes/main.tf:82-86`). | G-9 pool sizing | F-06, F-09 |
| E | Service tricks: ExternalName to the platform, externalIPs, LoadBalancer, NodePort | Refused by admission (`team_namespace.py:564-597`). Quota sets LoadBalancers, NodePorts and PVCs to 0 (`:102-104`). | — | Proven by E07.S1 (`backend/tests/db/k8s/test_team_environments_k8s.py::test_admission_and_quota`) |
| E | Deploy identity escalates or crosses namespaces | `team-deploy` ClusterRole bound per namespace: no secrets, exec, port-forward, tokens, RBAC, routes or policies (`team_namespace.py:418-437`). No API token in pods (`:345-356`). | — | **Proven** (§7) |
| E | Orchestrator (worker) compromise | Own ServiceAccount; `bind` only on two named roles (`team_namespace.py:848-938`); the scope policy keeps it in team namespaces (`:598-636`); listener policy (`:643-790`) | G-11 | F-06 |
| S/T | Team A hijacks B's or the platform's hostname | Teams can't create HTTPRoutes (deploy role). The platform writes them. Each event's listener admits only that event's team namespaces (`deployments/routes.py:107-118,355-366`). Platform listeners admit only `pathcreators-system` (`platform-gateway/templates/gateway.yaml:62-95`). Hostnames are unique per event in the DB (`orchestrator/state/models.py:92`, `orchestrator/reconcilers/web_address.py:185-200`). | G-12 listener params and issuers (fail closed until installed) | — |
| D | One team starves the node or cluster | ResourceQuota, LimitRange, pod and deployment counts (`team_namespace.py:96-118`) | G-9 pool sizing | Team apps are public by design: B's app is reachable from the internet, so from A too, through the Gateway. |
| T | Name collision or label injection through team names | Names end in the team UUID hex. Slugs are `[a-z0-9-]`. Labels carry UUIDs and constants only (`orchestrator/state/names.py:38-41,69-83`; `team_namespace.py:202-215`). | — | — |

### 6.2 Databases

| STRIDE | Threat | Mitigation | Go-live | Residual |
| --- | --- | --- | --- | --- |
| E/I | Team A's credentials open B's database or the maintenance DBs | One role and one database per team. `REVOKE ALL ON DATABASE … FROM PUBLIC`, CONNECT only for the owner. Public schema locked. NOCREATEDB and NOCREATEROLE, with a connection limit. Identifiers are pattern-checked and quoted. Only a SCRAM verifier is sent (`integrations/teams_database/admin.py:54,71-75,140-158,201-239`). 192-bit passwords (`orchestrator/reconcilers/database.py:169`). | **G-9 / G-11**: revoke public connect on `defaultdb`, Postgres 16+, `doadmin` owns `defaultdb` (otherwise the revoke silently skips it, `admin.py:190-198`) | **Proven**: B's DB, `postgres` and `template1` refused; no role attributes; `SET ROLE`, `GRANT`, `pg_authid`, `pg_read_file` and `COPY TO PROGRAM` refused (§7) |
| I | Sniff or redirect DB traffic | `verify-full` with the CA in the team's Secret (`team_namespace.py:953-956`). The server refuses plain text. | G-9: copy the DO CA into `team-db` | **Proven** (§7) |
| D | One team fills the shared teams server | Size states: 100 % read-only, 120 % stopped (`admin.py:15`, the size job) | — | **F-08** |
| E | Platform DB: app role abuse | App role is DML only. Audit log insert-only (`db/migrations/versions/20261128_14fda444b7f8_*.py:250-262`). The migrations URL reaches only the migration Job (`infra/helm/pathcreators/templates/_helpers.tpl:42-71`). DB firewalls trust only the system pool (`infra/terraform/modules/do-databases/main.tf:8-16`). | G-7 | F-14 |
| I | Teams admin URL leaks | Mounted in the worker only (`infra/helm/pathcreators/values.yaml:251-256`) | G-11, G-11b | F-01 (every other secret is everywhere) |

### 6.3 Close-policy encrypted copies (`backend/…/team_close/`)

| STRIDE | Threat | Mitigation | Go-live | Residual |
| --- | --- | --- | --- | --- |
| I/T | Read, swap, reorder or truncate a copy | Per-copy AES-256-GCM data key; nonce = random prefix + counter; AAD binds store key, frame index and last-frame flag (`team_close/crypto.py:50-55,95-125,171-173`) | G-32 mount `credentials_master_key` in the worker | Master key is in every pod (F-01). |
| T | Path traversal, or leftover plaintext | Store-key format checked, paths confined, folders 0700 and files 0600, leftovers cleaned (`team_close/storage.py:237-251,271-281,316-340`) | G-32 shared volume or object storage (the chart has none yet) | — |
| T | Command injection in pg_dump | No shell. The password is passed in the environment (`team_close/pgdump.py:66-84,117,158-183`). | G-32 pg tools at the server major version | — |
| I | Team A downloads B's copy | Members only, bound to the user, single-use (atomic claim), expiring, hashed token, audited (`team_close/service.py:444-541`) | — | **Proven**: A's leader is refused on B's download endpoint (§7); F-16 |

## 7. Isolation suite (NFR-02)

`just isolation` (`scripts/isolation/run.sh`) runs `backend/tests/isolation/`:
- the in-process parts run against real Postgres (testcontainers);
- the cluster part runs on local staging `pc-e01s2`, in namespaces `pc-e14s1-*`, deleted at the end;
- `just isolation --no-cluster` runs only the in-process parts. A missing cluster is a failure, not a skip.

Every refusal sits next to a positive control, so a dead target or a broken probe can't pass for isolation.

| Layer (NFR-02) | Test file | What it proves |
| --- | --- | --- |
| Cluster: namespace and network policy | `test_cross_cluster_k8s.py` | Both directions: A↔B pod IP, Service name and ClusterIP are refused. Non-team namespace → team app is refused. Team pods are refused **every** TCP Service port that exists on the shared cluster in `pathcreators-system`, `pathcreators-teams-db`, `monitoring`, `envoy-gateway-system`, `cert-manager` and `kube-system`, with ready endpoints as the control. The API Service and server `:6443`, kubelet `:10250`, node `:80` and `169.254.169.254` are refused. No API token in team pods. |
| Cluster: deploy identity | `test_cross_cluster_k8s.py` | A's `deploy` token: nothing in B (pods, logs, deployments, secrets, services, exec, port-forward, tokens), nothing in the platform or DB namespaces, no namespaces, nodes or routes |
| Database | `test_cross_cluster_k8s.py` | Each team uses its own DB over TLS (control). A can't open B's, `postgres` or `template1`. No role attributes. No membership of B's role, no `SET ROLE` or `GRANT`. `pg_authid`, `CREATE DATABASE/ROLE`, `pg_read_file` and `COPY TO PROGRAM` refused. B's tables invisible. A's password with B's user refused. Plain text and a wrong host name refused. The DB is unreachable from non-team namespaces. |
| Git | `test_cross_repo.py` | Collaborator and invitation lists hold only their own team. A's people can't `ls-remote`, clone or push B's repo (B's history is unchanged) and get 404 on B through GitHub REST. A's leader gets 404 on B through PathCreators. Each repo's `PC_KUBECONFIG` names only its own namespace. Each `ghcr-pull` token is scoped to its own repo with `packages: read`. A's OIDC deploy report lands on A only. |
| Gateways and tokens | `test_cross_team_tokens.py` | AI usage is charged to the token's team despite spoofed headers, `?team_id=` and `metadata.user_id`. A exhausting its quota leaves B whole, and A can't borrow B's. Forged, tampered, `Basic` and missing tokens get 401 before any upstream call. Design searches are charged per token team, with separate quotas. The design MCP endpoint gives 401 without a live token, whatever session id. |
| Web API | `test_cross_team_tokens.py` | A member session gets 404 on all 15 of B's team-page endpoints (200 or 403 on A's own, as the control). A's leader gets 404 on all 14 of B's write endpoints, including E10.S3's inspiration search, which would spend B's design searches; B's member list is unchanged. Members and managers of another event get none of 9 manager views. Another event's manager can't approve, provision or suspend B. A builder token opens no browser endpoint. `/api/creator/session`, `/api/ai-usage/me` and `/api/creator/me` take the team from the token, never from the request. |
| PathCreators MCP tools and team-page diagnostics (E10.S2) | `test_cross_team_context.py`, `test_cross_cluster_k8s.py` | Each team's environment, deploys, failed-deploy output, intake and log reading carry markers only that team has. All four tools answer with the token's own markers and none of the other team's, both ways, with and without spoofed arguments (team id, namespace, repository, pod, run, `lines=1000`) and headers. The collector reads each namespace once, each stored reading holds only its own pods, and `app_logs` never shows the other namespace. A suspended team, a suspended builder and a revoked token are refused while the other team keeps working. `/api/team-context/teams/{B}`: 200 for B's members and B's manager; 404 with nothing leaked for A's builder, A's leader and another event's manager; 401 signed out or with a builder token. On the cluster, the real `DeployTokenLogReader` reading A never returns B's pod or lines, and A's reader gets 403 listing B's pods, reading B's logs or reading A's own Secret. `/api/team-context/teams/{id}` and `/api/creator/deploys` are also in the web API matrix above. |

**Latest local run:** see the E14.S1.T2 report. Strict xfails: F-02, F-09, F-19. A strict xfail that starts passing fails the run, so whoever merges the fix must remove the marker.

Cross-namespace probing builds on E07.S1's checks (`backend/tests/db/k8s/test_team_environments_k8s.py`), extended to both directions and every live platform Service. Repo membership sync (join, leave, rename) is E07.S6's (`backend/tests/db/test_team_repo_membership_sync.py`).

## 8. Go-live items that carry security weight

These items in [`go-live.md`](../ops/go-live.md) are part of the threat model. Until they are done, the mitigation above is not in force on DigitalOcean:

- **G-9 / G-11.** Add the DOKS API endpoint `/32` to `team_namespace_internet_except`. Revoke public connect on `defaultdb`. Run Postgres 16+. The teams DB CA goes into `team-db`. Install the team policies with `mode=cluster`.
- **G-4 / G-2.** Make `control_plane_allowed_cidrs` mandatory in production (today it is optional, and empty means open).
- **G-8 / G-8b / G-8c.**
  - Use one App per environment, and a separate org per environment (F-07).
  - `PATHCREATORS_GITHUB_MODE=app` makes missing credentials stop start-up.
  - Set `PATHCREATORS_GITHUB_ORG`, or the deploy-report org check is skipped.
  - Confirm GHCR repository scoping.
- **G-12.** Install the listener params with the real `appsDomain` and issuers.
- **G-6.** Set `PATHCREATORS_TRUSTED_PROXY_CIDRS` to the proxy range only; client-IP anomaly flagging depends on it.
- **G-25 / G-32.** Keep `credentials_master_key` out of pods that don't need it (F-01).
- **G-26 / G-29 / G-31.**
  - Release builds embed the production key, and the `release` environment has required reviewers.
  - Pin `PATHCREATORS_CREATOR_RELEASE_VERSION` (F-18).
  - Publish the key fingerprint outside the server.

## 9. Recommended plan changes

- F-01, F-02, F-04, F-05, F-08 and F-15 are being fixed on `chore/security-batch-1`. F-03, F-06, F-07 and F-09 go in security batch 2. The rest (F-10 to F-14, F-16 to F-19) are not scheduled yet: put them into E14.S6 or a hardening story before the pilot.
- E10.S2's tools take the team from the token, and the isolation suite now proves it.
- CI: `.github/workflows/isolation.yml` runs `just ci-isolation` against the stand-in once `PC_ISOLATION_RUNNER` names a self-hosted runner that can reach it (`docs/engineering/ci-cd.md`). Registering that runner needs the GitHub repository (G-1, G-4).
