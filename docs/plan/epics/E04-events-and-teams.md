# E04 — Sign in, set up events, form teams

| | |
| --- | --- |
| **Outcome** | People sign in with their PathCreators accounts (email magic link), event managers create events, and leaders form teams with members marked as participants or builders. |
| **Why in this order** | Every later capability (tokens, repos, quotas) belongs to a team in an event. |
| **Requirements** | EVT-01, EVT-02, REG-01 … REG-06, OPS-03, ADR-006 |
| **Depends on** | E01, E03.S2, E02.S4.T1 (ADR-006) |
| **Size** | 3 stories · 12 tasks · 17 ideal days |
| **Sprints** | S1 |

## The running story

> An event manager signs in with their email and creates "Build Night Beirut" with dates, window, team limit and caps. A leader signs in, registers a team and emails invites. Members click the link, sign in with their email and mark themselves as builders. Every admin action shows up in the audit log.

Each story below is a vertical slice that runs on staging and is demoed at the sprint review. Its tasks are listed in build order.
**Depends on** lists what must be merged before an agent may start the story. **Zones** lists the shared code areas it writes; two stories sharing a zone never run at the same time (see [`../dependencies.md`](../dependencies.md)).

Task status: `[ ]` to do · `[~]` in progress · `[x]` done. Then run `python3 docs/plan/tools/update_progress.py`.

### E04.S1 — I sign in with my PathCreators account

> **As a** participant, **I want** to sign in with just my email address, **so that** I don't have to create or remember a password.

Owner decision (2026-11-28, ADR-006): PathCreators has its own accounts and does not depend on Pathfinder auth.

**Sprint:** S1 · **Delivers:** §3 roles, INS-02 prerequisite · **Estimate:** 6d

**Depends on:** E01.S1, E02.S4.T1, E03.S2 · **Zones:** be-auth, be-email, fe-shell

**Acceptance criteria**

- Sign-in by email magic link with a one-time code (ADR-006) works on staging, behind an `IdentityProvider` interface so another provider can be added later
- Links and codes are single-use, expire within 15 minutes, are rate-limited per email and per IP, and the response never reveals whether an email has an account
- First sign-in creates the account; sign-out ends the server-side session
- Sessions are server-side with secure cookies
- Roles (participant, builder, leader, event manager, admin) are enforced by permission guards
- A dev-only local login exists for development

**Demo:** Sign in on staging with an email address (link or code from the mail), see your name and role, sign out.

**Tasks**

- [~] **E04.S1.T1** Email service behind an SMTP interface, templates, Mailpit locally (moved from E04.S3) · 1.5d · deps: —
- [ ] **E04.S1.T2** Own accounts: `IdentityProvider` interface, email magic link + one-time code (single-use, 15-min expiry, rate limits, no account enumeration), server-side sessions, logout; dev-only local login · 2.5d · deps: E04.S1.T1
- [ ] **E04.S1.T3** User/role model and permission guards (participant, builder, leader, event manager, admin) · 1.5d · deps: E04.S1.T2
- [ ] **E04.S1.T4** Frontend: email sign-in (enter email, check your email, enter code), sign-out, current user, role-aware navigation · 0.5d · deps: E04.S1.T3

### E04.S2 — An event manager sets up an event

> **As a** event manager, **I want** to create and edit an event with its dates, window, limits and caps, **so that** teams can register for it.

**Sprint:** S1 · **Delivers:** EVT-01, EVT-02, OPS-03 · **Estimate:** 5d

**Depends on:** E04.S1 · **Zones:** domain-events, be-audit, fe-events

**Acceptance criteria**

- Create and edit: name, dates, build start, window open/close, max teams, max team size, default quotas, spend cap
- Validation of dates and windows
- A capacity warning when teams × builders × quota exceeds the configured upstream capacity (Claude, Mobbin)
- Every create/edit is written to the audit log

**Demo:** Create an event, set an oversized team limit, and see the capacity warning.

**Tasks**

- [ ] **E04.S2.T1** Event model, migration and API with validation · 1.5d · deps: —
- [ ] **E04.S2.T2** Audit log service + hooks (first used by event actions) · 1d · deps: E04.S2.T1
- [ ] **E04.S2.T3** Capacity estimate and warning against configured upstream capacity · 1d · deps: E04.S2.T1
- [ ] **E04.S2.T4** Frontend: event list, create/edit form, capacity warning · 1.5d · deps: E04.S2.T1

### E04.S3 — A leader forms a team and invites members

> **As a** team leader, **I want** to register my team and invite members, who mark whether they will build, **so that** our team exists in PathCreators with the right people.

**Sprint:** S1 · **Delivers:** REG-01 … REG-06 · **Estimate:** 6d

**Depends on:** E04.S2 · **Zones:** domain-teams, fe-team-page-shell

**Acceptance criteria**

- A signed-in user registers a team and becomes its leader. One team per person per event is enforced.
- Invites by email and join link. Max team size is enforced.
- Each member is marked participant or builder (own flag editable, leader can edit anyone's)
- Leadership transfer and team withdrawal work
- A basic team page lists members and roles

**Demo:** The leader invites two people. One joins via email, one via link, and one marks themselves as a builder.

**Tasks**

- [ ] **E04.S3.T1** Team and Membership models + registration API with the one-team-per-event rule · 1d · deps: —
- [ ] **E04.S3.T2** Invites (email + join link, using the E04.S1 email service and a private invite template) with max size; join flow API · 1.5d · deps: E04.S3.T1
- [ ] **E04.S3.T3** Participant/builder flag with edit rules; leadership transfer; withdrawal · 1.5d · deps: E04.S3.T2
- [ ] **E04.S3.T4** Frontend: register team, join flow, member management, basic team page · 2d · deps: E04.S3.T2
