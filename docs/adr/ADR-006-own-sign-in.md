# ADR-006: PathCreators' own accounts and sign-in

- **Status:** Accepted — owner decision 2026-11-28 ([ADR-010](ADR-010-internal-use-upstreams-and-accounts.md), Decision 5)
- **Date:** 2026-11-28
- **Story:** E02.S4.T1 · **Covers:** A-7, D-13, INS-02 · **Informs:** E04.S1 (web auth), INS-02 (CLI device flow), secrets `magic_link_secret` and `smtp_password`

## Context

Requirements A-7 and D-13 originally assumed shared Pathfinder sign-in. Pathfinder uses Supabase email/password; no OIDC provider. The owner decided that PathCreators is internal-only and has **its own accounts and sign-in, with no dependency on Pathfinder auth**.

## Decision drivers

- No dependency on another team or service to sign in.
- No passwords to store, reset or lock out.
- Works when the email is read on a phone and the browser is on a laptop.
- Tokens stay off the browser (server-side sessions).
- A stable internal user id, so another provider can be added later without a rewrite.

## Decision

Sign-in is an **email magic link plus a 6-digit one-time code in the same email**, behind an `IdentityProvider` interface.

### `IdentityProvider` interface

- `start(email, request_meta) -> None`: begins a sign-in (sends the email). Always returns the same outcome, whatever the email.
- `complete(proof, request_meta) -> VerifiedIdentity | Failure`: proof is a link token or (email, code).
- `VerifiedIdentity = (issuer, subject, email, email_verified)`. For this adapter `issuer = "pathcreators:email"` and `subject` is the normalised email.
- The session layer and the user model see only `VerifiedIdentity`. A second adapter (for example Pathfinder OIDC, later) plugs in here.

### Link and code

- One email carries both a link and a 6-digit code. The code lets a user read the email on one device and type the code on another.
- Link token: at least 128 bits from a CSPRNG. Code: 6 digits from a CSPRNG.
- Both are **single-use**, expire after **15 minutes**, and are **stored hashed** (HMAC-SHA-256 keyed with `magic_link_secret`). Using either one invalidates both. A new request invalidates earlier unused ones for that email.
- **Code attempt limit:** 5 wrong codes for one sign-in request invalidates it; the user requests a new email.
- **Rate limits** (Redis counters): per email (e.g. 5 emails per hour) and per IP (e.g. 20 starts per hour, plus a cap on code attempts per IP). Values are configuration; tune in the pilot.
- **No account enumeration:** the "check your email" response, its timing and status code are the same for known, unknown and rate-limited emails. Rate-limited addresses simply get no new email.
- **Link opens a confirm page.** `GET /auth/link?token=…` renders a page with a "Sign in" button; only the `POST` from that page consumes the token. Mail scanners and link previewers prefetch GET links, which would otherwise burn the token. The confirm page sets `Referrer-Policy: no-referrer` and does not load third-party resources.

### Session

- Server-side session store; the browser holds only an opaque session id.
- Cookie: `HttpOnly`, `Secure`, `SameSite=Lax`, host-only (`__Host-` prefix), `Path=/`.
- **Session rotation on sign-in:** a new session id is issued at sign-in (no fixation). Sign-out deletes the server-side session.
- Idle and absolute lifetimes are configuration (proposed: 7 days idle, 30 days absolute). State-changing requests carry CSRF protection.

### Accounts

- **Account created on first successful sign-in** (verified email). Users get a PathCreators UUID; the `(issuer, subject)` pair is stored in a separate identities table so more providers can link to the same user later.
- Never key data on email alone; it is an attribute of the identity, not the user id.
- Roles (organiser, builder, participant) are PathCreators' own.

### Development

- A **dev-only local login** (pick a seeded user, no email) exists only when the app runs in the `local` environment. It is not compiled into, or is hard-disabled in, staging and production, and the app refuses to start if it is enabled outside `local`. Locally, emails go to Mailpit.

### CLI (INS-02)

The `creator` device flow (OAuth 2.0 Device Authorization Grant, RFC 8628) **rides on the web session**: the user opens the verification URL, signs in with the magic link or code if not already signed in, and approves the device. No password or code is typed into the terminal other than the device user code.

### Secrets and email

- `magic_link_secret`: HMAC key for hashing link tokens and codes. Rotating it invalidates outstanding emails only.
- SMTP credentials (`smtp_password`, plus host/user as configuration) for a transactional provider behind the existing SMTP interface.
- **Deliverability:** send from a domain we control with **SPF and DKIM** (and a DMARC policy), through a **transactional email provider**, not a shared mailbox. Monitor bounces and complaints. Plain, short email; the code is in the subject or first line so it shows in notifications. Provider choice is open (implementation plan §3, Email).

## Implementation notes and accepted risks (E04.S1, review follow-up)

How E04.S1 built the rules above, where it refines them:

- **The link token rides in the URL fragment** (`/sign-in/link#token=…`), not the query
  string, so it never reaches a server log or a `Referer` header. The confirm page first shows
  the masked address the link signs in as (`b***@example.org`, via a non-consuming preview),
  and says so when it would replace a different signed-in account. After such a switch the
  app shows a notice. This blunts login CSRF (someone sending you *their* link).
- **Targeted lockout mitigation.** Limits are keyed so the owner's own requests keep working:
  - emails: 5 per address **per IP** per hour, and 20 per address from anywhere (inbox-flood
    cap); a new email only replaces earlier ones **from the same IP**, so other people's
    requests can't cancel yours;
  - codes: 5 attempts per address per IP and 20 per address per hour, across emails; each
    email's *code* stops after 10 wrong tries from anywhere, but **its link keeps working**
    (256-bit token, not guessable), and signing in closes every open email for the address.
  This replaces "5 wrong codes invalidate the request" and "a new request invalidates earlier
  ones" from the decision above.
- **Redis down:** staging and production fail closed (sign-in answers 503 "try again in a
  minute"); local and test fail open. Code guesses stay capped per email in Postgres either way.
- **Client IP:** only proxies in `trusted_proxy_cidrs` may set `X-Forwarded-For`; staging and
  production refuse to start without it.

### Accepted risks

- **Distributed email exhaustion.** An attacker with 20+ IPs can use up an address's 20
  emails per hour; the owner gets no *new* email until the window passes. Emails already
  delivered keep working (only same-IP requests replace them). Impact: up to an hour's delay
  for one person. If it happens: block the source IPs at the ingress and tune the limits
  (they are configuration).
- **Distributed code exhaustion.** An attacker with several IPs can use up an address's 20
  code attempts per hour, so codes stop working for the owner for that hour. The link in the
  email still signs them in. Impact: the owner must use the link on the device that should be
  signed in.
- **Brute force odds.** With up to 5 open emails per address compared per guess and each
  email's code capped at 10 wrong tries, an attacker gets at most 20 guesses per address per
  hour, each matching at most 5 of 10^6 codes: about 10^-4 per address per hour.
- **Inbox flooding.** Up to 20 sign-in emails per address per hour can be triggered by others.
- **Shared networks.** Per-IP limits (60 sign-in requests, 100 code/link attempts per hour)
  are shared by everyone behind one NAT, e.g. a build-night venue. Values are configuration.

## Alternatives

- **Pathfinder OIDC.** Rejected by the owner: Pathfinder has no OIDC provider, and it would add an external dependency. It may be added later as a second `IdentityProvider` adapter.
- **Email + password.** Rejected for v1: password hashing, resets, lockout and breach handling for little gain.
- **Social login (Google, GitHub, …).** Not needed for an internal tool; can be another adapter later if asked for.

## Consequences

- E04.S1 builds the `IdentityProvider` interface and the email adapter; it does not wait on anyone.
- `magic_link_secret` and the SMTP secrets replace `pathfinder_oidc_client_id/secret` in the secrets manifest (manifest change is done through its own zone, not by this story).
- Sign-in depends on email delivery. Deliverability is a tracked risk (implementation plan §13); the code helps when links are mangled or opened on another device.
- If Pathfinder sign-in is added later, linking is by `(issuer, subject)` with user confirmation; email match is only a hint.

## Optional: navigation linking with Pathfinder

- PathCreators runs on its own sub-domain (D-13, e.g. `pathcreators.faithtech.com`), deployed independently.
- If the Pathfinder team agrees, Pathfinder adds a plain nav link or dashboard card to PathCreators, and PathCreators links back. Users sign in to PathCreators with its own sign-in. Nothing else is shared.
