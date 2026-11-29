# E07 — Teams ship their app

| | |
| --- | --- |
| **Outcome** | An approved team gets its environment automatically, creates its repo from the team page, and every push deploys its app (with its own database) to a public URL. |
| **Why in this order** | Once builders can talk to Claude, the next step is shipping what they build. This completes the single-team path (M1). |
| **Requirements** | PROV-01 … PROV-04, GIT-01 … GIT-09, HOST-01 … HOST-04, DATA-01 … DATA-03, INS-06, M-8 |
| **Depends on** | E05.S4, E06, E02.S3 |
| **Size** | 6 stories · 20 tasks · 30 ideal days |
| **Sprints** | S3, S4 |

## The running story

> The moment the team is approved, PathCreators prepares its namespace and database. The leader clicks **Create repository**. The repo appears in the FaithTech org from the starter template, and every member gets a GitHub invite. Maya re-runs the installer, which sees her accepted invite and clones the repo. She asks Claude to change the homepage, commits and pushes, and minutes later the change is live at the team URL, reading from the team's own database. When a new member joins, they're invited automatically.

Each story below is a vertical slice that runs on staging and is demoed at the sprint review. Its tasks are listed in build order.
**Depends on** lists what must be merged before an agent may start the story. **Zones** lists the shared code areas it writes; two stories sharing a zone never run at the same time (see [`../dependencies.md`](../dependencies.md)).

Task status: `[ ]` to do · `[~]` in progress · `[x]` done. Then run `python3 docs/plan/tools/update_progress.py`.

### E07.S1 — An approved team gets its environment automatically

> **As a** team leader, **I want** our hosting space and database ready without asking anyone, **so that** we can ship from day one.

**Sprint:** S3 · **Delivers:** PROV-01 (a, b), PROV-02 … PROV-04, HOST-01, HOST-03, HOST-04, DATA-01, DATA-03 · **Estimate:** 11.5d

**Depends on:** E01.S2, E02.S3, E04.S3 · **Zones:** orchestrator-core, int-k8s, helm-team

Plan change 2026-11-29: the reconcilers start once teams exist. Only the end-to-end trigger from approval (T6) waits on E05.S4.T1.

**Acceptance criteria**

- On `team.approved`: a namespace from the team template (quota, limits, default-deny network policy, namespace-scoped deploy identity) and a DB + role on the team DB cluster, with credentials as a namespace Secret
- State follows §6.2 and reaches **AwaitingRepo**
- Idempotent, retried with backoff. One team's failure doesn't block others.
- The console shows each part's status with Retry / re-provision
- Team A's pod can't reach team B's pod or DB

**Demo:** Approve two teams. Both reach AwaitingRepo. Inject a failure into one and it retries while the other is unaffected.

**Tasks**

- [x] **E07.S1.T1** TeamEnvironment state machine (§6.2) + reconciler framework on Procrastinate · 1.5d · deps: —
- [x] **E07.S1.T2** Team namespace Helm chart: ResourceQuota, LimitRange, default-deny NetworkPolicy, deploy ServiceAccount + RBAC · 2d · deps: —
- [x] **E07.S1.T3** Namespace reconciler (Kubernetes client) · 2d · deps: E07.S1.T1, E07.S1.T2
- [x] **E07.S1.T4** Team database reconciler (DB + role + size limit + namespace Secret) · 2d · deps: E07.S1.T1
- [x] **E07.S1.T5** Retries, failure isolation, alerts; console status + retry / re-provision actions · 2d · deps: E07.S1.T3, E07.S1.T4
- [x] **E07.S1.T6** Integration tests on k3d + local Postgres (multi-team, failure injection, isolation) · 2d · deps: E07.S1.T5, E05.S4.T1

### E07.S2 — The leader creates the repository and everyone is invited

> **As a** team leader, **I want** to click **Create repository** and have every member invited, **so that** our team has a shared place for code without GitHub admin work.

**Sprint:** S4 · **Delivers:** GIT-01 … GIT-03, GIT-05, GIT-06, D-14 · **Estimate:** 8d

**Depends on:** E02.S3, E05.S2, E07.S1 · **Zones:** orchestrator-core, int-github, template-repo

**Acceptance criteria**

- The button appears once the environment is AwaitingRepo and lists builders missing GitHub usernames
- The repo is created in the FaithTech org from the starter template (private), with workflow secrets/variables set
- Every member with a username is invited as an outside collaborator with write access. Late usernames are back-filled.
- Invite status (not invited / pending / accepted) is shown with resend. Webhooks are signature-verified.
- The environment reaches **Ready**

**Demo:** The leader clicks the button, members get GitHub emails, and the status flips to accepted as they accept.

**Tasks**

- [x] **E07.S2.T1** GitHub App on the FaithTech org: permissions, installation, webhook endpoint with signature verification · 1d · deps: —
- [x] **E07.S2.T2** Starter template repo v1: skill-friendly structure, Dockerfile, beginner README · 1.5d · deps: —
- [x] **E07.S2.T3** Create-repository API + job: template, secrets/variables, invites, state → Ready · 2d · deps: E07.S2.T1, E07.S2.T2
- [x] **E07.S2.T4** Precondition listing + automatic back-fill invites · 1d · deps: E07.S2.T3
- [x] **E07.S2.T5** Invite status via webhooks (+ polling fallback) and resend · 1d · deps: E07.S2.T3
- [x] **E07.S2.T6** Frontend: Create repository button, name suggestion, invite list with resend · 1.5d · deps: E07.S2.T3, E07.S2.T5

### E07.S3 — I get the team repo on my laptop

> **As a** builder, **I want** the installer to get me into the team repo, **so that** I can commit from my own device straight away.

**Sprint:** S4 · **Delivers:** INS-06, INS-10 (repo checks) · **Estimate:** 2.5d

**Depends on:** E06.S5, E07.S2 · **Zones:** —

**Acceptance criteria**

- The installer checks the repo exists and my invite is accepted, guiding me if not
- It ensures git can sign in as me (existing login or browser sign-in) and clones the repo
- `doctor` covers invite and remote checks

**Demo:** A builder with a pending invite runs the installer, is told to accept, accepts, re-runs, and the repo is cloned.

**Tasks**

- [ ] **E07.S3.T1** CLI GitHub step: invite check + guidance, git auth, clone; `doctor` repo checks · 2d · deps: —
- [ ] **E07.S3.T2** Team page: invite and clone items in the builder's steps · 0.5d · deps: E07.S3.T1

### E07.S4 — A push puts our app live

> **As a** builder, **I want** every push to `main` to deploy our app to a public URL, **so that** we see and share what we build.

**Sprint:** S4 · **Delivers:** GIT-07, GIT-08, HOST-02 · **Estimate:** 4.5d

**Depends on:** E07.S2 · **Zones:** template-repo, helm-team

**Acceptance criteria**

- The template workflow builds, pushes to the registry and deploys into the team namespace with the namespace-scoped identity
- The team URL serves with valid TLS after the first deploy
- Deployments are recorded and their status is shown on the team page
- No secrets are committed (secret scanning on the template)

**Demo:** Change the homepage, push, and watch the deploy status go green and the change go live.

**Tasks**

- [~] **E07.S4.T1** Template deploy workflow: build, push, deploy, report status to PathCreators · 3d · deps: —
- [ ] **E07.S4.T2** Per-team ingress + TLS host in the namespace chart · 0.5d · deps: —
- [ ] **E07.S4.T3** Deployment records + status/URL on the team page · 1d · deps: E07.S4.T1

### E07.S5 — Our app uses its own database

> **As a** builder, **I want** a database for our app, with an easy local setup, **so that** our app can store real data without me running infrastructure.

**Sprint:** S4 · **Delivers:** DATA-02, DATA-03, D-08 · **Estimate:** 2d

**Depends on:** E07.S4 · **Zones:** template-repo

**Acceptance criteria**

- The pod receives DB credentials as secrets. Migrations run in the pipeline.
- The template ships a local Postgres (compose) for development
- Size limits enforced. The console flags teams near the limit.

**Demo:** The app saves a record on staging and reads it back after a redeploy.

**Tasks**

- [ ] **E07.S5.T1** Template: local Postgres compose, migration convention, pipeline migration step, DB secret wiring · 1.5d · deps: —
- [ ] **E07.S5.T2** DB size monitoring + console flag · 0.5d · deps: —

### E07.S6 — Repo access follows team membership

> **As a** team leader, **I want** repo access to follow our team list, **so that** newcomers get in and leavers lose access without manual steps.

**Sprint:** S4 · **Delivers:** GIT-04 · **Estimate:** 1.5d

**Depends on:** E07.S2 · **Zones:** int-github

**Acceptance criteria**

- Join, leave and username changes reach GitHub within 5 min
- Changes are audited

**Demo:** Add a member: invited. Remove one: access revoked.

**Tasks**

- [~] **E07.S6.T1** Membership sync job (join / leave / username change) · 1.5d · deps: —
