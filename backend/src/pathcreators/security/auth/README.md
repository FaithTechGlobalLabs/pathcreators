# Sign-in, sessions and roles (E04.S1, ADR-006)

PathCreators has its own accounts. People sign in with an **email link or a 6-digit code**
from the same email, or, once an organiser has sent them an invite link, with an **email
and password** (X-8, below).

## How sign-in works

1. The web app calls `GET /api/auth/session`. It answers who is signed in and gives a CSRF
   token for the next POST.
2. `POST /api/auth/sign-in {email}` always answers `202 {"status": "check_email"}`, whether or
   not the address has an account and whether or not it is rate limited. The email is sent
   after the response, so the timing does not tell either.
3. The email has a code (in the subject, so it shows in notifications) and a link,
   `<public URL>/sign-in/link#token=…`. The token is in the URL fragment, so browsers never
   send it to a server or in a `Referer` header.
4. The person types the code (`POST /api/auth/sign-in/code`), or opens the link. The link
   page first shows which address it signs in as, masked (`POST
   /api/auth/sign-in/link/preview`, which uses nothing), then the person presses **Sign in**
   (`POST /api/auth/sign-in/link`). Mail scanners that open links never sign anyone in.
5. The first successful sign-in creates the account. Every sign-in starts a new server-side
   session (any older session in that browser is ended) and sets an `HttpOnly`,
   `SameSite=Lax` cookie. Outside local development the cookie is also `Secure` and named
   `__Host-pc_session`. If the browser was signed in to a *different* account, the answer
   says so (`switched_from`) and the web app shows a notice.
6. `POST /api/auth/sign-out` deletes the server-side session.

| Rule | Value | Setting (`PATHCREATORS_…`) |
| --- | --- | --- |
| Link and code lifetime, single use | 15 minutes (maximum) | `AUTH_SIGN_IN_TTL_SECONDS` |
| Emails per address, from one IP | 5 per hour | `AUTH_START_LIMIT_PER_EMAIL_IP` |
| Emails per address, from anywhere | 20 per hour | `AUTH_START_LIMIT_PER_EMAIL` |
| Sign-in requests per IP | 1,000 per hour (a build night shares one network) | `AUTH_START_LIMIT_PER_IP` |
| Code attempts per address, from one IP | 5 per hour, across emails | `AUTH_CODE_LIMIT_PER_EMAIL_IP` |
| Code attempts per address, from anywhere | 20 per hour, across emails | `AUTH_CODE_LIMIT_PER_EMAIL` |
| Wrong codes before one email's code stops (its link keeps working) | 10 | `AUTH_CODE_MAX_ATTEMPTS` |
| Code and link attempts per IP | 3,000 per hour (a venue NAT; a link preview and its use count twice) | `AUTH_VERIFY_LIMIT_PER_IP` |
| Session idle / absolute lifetime | 7 days / 30 days | `AUTH_SESSION_IDLE_SECONDS`, `AUTH_SESSION_ABSOLUTE_SECONDS` |

A new email replaces earlier unused ones only from the same IP, and signing in closes every
open email for the address. The limits are keyed so other people can't lock you out; what is
left is listed under "Accepted risks" in ADR-006.

Rate limits use Redis (core setting `redis_url`), shared by every API replica. If Redis is
down, staging and production **fail closed**: sign-in answers 503 `try_again_shortly`
("Sign-in is busy right now. Try again in a minute.") until it is back. Local and test fail
open, and without Redis at all they count in memory.

Per-IP limits use the real client address: only proxies listed in `trusted_proxy_cidrs`
(core setting; falls back to `FORWARDED_ALLOW_IPS`, which the Helm chart sets) may set
`X-Forwarded-For`, and staging/production refuse to start without it.
The app is the single place this trust lives (`create_app` adds the proxy-headers middleware;
`run()` starts uvicorn with proxy headers off).

Link tokens (256 bits) and codes are stored only as HMAC-SHA-256 keyed with
`magic_link_secret`. Session tokens are stored as SHA-256.

## Invite links and passwords (X-8)

An organiser makes a single-use link (`/invite#token=…`); opening it sets up a new account
with a password, or (a reset link) sets a new password for an existing one. Afterwards the
person signs in with `POST /api/auth/sign-in/password`. Details and the security rules:
[ADR-006 amendment](../../../../../docs/adr/ADR-006-own-sign-in.md), the code in
`security/invites/` and `security/passwords/`.

| Rule | Value | Setting (`PATHCREATORS_…`) |
| --- | --- | --- |
| Setup link lifetime | 7 days by default, 1–30 | per link |
| Reset link lifetime | 24 hours | — |
| Password tries per address, from one IP | 10 per hour | `AUTH_PASSWORD_LIMIT_PER_EMAIL_IP` |
| Password tries per address, from anywhere | 30 per hour | `AUTH_PASSWORD_LIMIT_PER_EMAIL` |
| Password tries per IP | 3,000 per hour (a venue NAT) | `AUTH_PASSWORD_LIMIT_PER_IP` |
| Password | 12–128 characters, not the email, not a common password | — |

```sh
# links on the command line (local; on Kubernetes: kubectl -n pathcreators-system exec deploy/pathcreators-api --)
uv run python -m pathcreators.domain.users invite --role participant --count 5
uv run python -m pathcreators.domain.users invite --reset --email maya@example.org
```

## Using the guards in your feature

```python
from fastapi import Depends
from pathcreators.domain.users.roles import Role
from pathcreators.security.auth.dependencies import (
    CurrentUser,
    OptionalUser,
    csrf_protect,
    require_event_role,
    require_role,
)


@router.get("/api/things")
async def things(user: CurrentUser): ...  # 401 if not signed in


@router.post("/api/events", dependencies=[Depends(require_role(Role.EVENT_MANAGER))])
async def create_event(): ...  # 403 unless manager/admin


@router.patch("/api/events/{event_id}/teams/{team_id}")
async def edit_team(user=Depends(require_event_role(Role.LEADER))): ...
```

- Every guard checks the CSRF token on POST/PUT/PATCH/DELETE. A public route that changes
  state adds `dependencies=[Depends(csrf_protect)]`.
- The web app sends the token as `X-CSRF-Token`; requests the browser marks
  `Sec-Fetch-Site: cross-site` are refused.
- Errors are `{"detail": {"code": "...", "message": "..."}}` with codes `not_signed_in`
  (401), `forbidden` (403) and `csrf_failed` (403).

The Creator device flow (E06.S1, INS-02) rides on this session: its browser approval page
uses the web app's route guard, and its approve endpoint depends on `require_user`.

## Roles

| Role | Where it comes from | Scope |
| --- | --- | --- |
| `participant` | every signed-in account; per event, team membership | platform / event |
| `builder`, `leader` | team membership (E04.S3 registers an `EventRoleSource`, see `roles.py`) | event |
| `event-manager` | granted with the command below | every event, or one event |
| `admin` | granted with the command below | platform; passes every check |

## Admin bootstrap: granting admin and event manager

Run where the API runs, with the same database settings:

```sh
# local (reads .secrets/database_url)
cd backend
uv run python -m pathcreators.domain.users grant --email you@example.org --role admin
uv run python -m pathcreators.domain.users grant --email sam@example.org --role event-manager
uv run python -m pathcreators.domain.users grant --email sam@example.org --role event-manager --event <event-id>
uv run python -m pathcreators.domain.users revoke --email sam@example.org --role event-manager
uv run python -m pathcreators.domain.users list

# staging / production
kubectl -n pathcreators-system exec deploy/pathcreators-api -- \
  python -m pathcreators.domain.users grant --email you@example.org --role admin
```

`grant` refuses an account an invite link set up until its address is proven by an email
sign-in; `grant --reclaim` wipes its password, sessions, tokens and device approvals first.

If the person has never signed in, `grant` creates the account first. It becomes theirs the
first time they sign in with that address; nobody can use it without the email. Roles show
up on their next page load.

## Dev-only local login

`PATHCREATORS_AUTH_DEV_LOGIN_ENABLED=true just up` adds a **Developer sign-in** box to the
sign-in page: sign in as any address, no email. It works only when the environment is
`local` **and** the public URL is `http://127.0.0.1` or `http://localhost`. In any other
case the API refuses to start, and the endpoint answers 404 regardless
(`tests/unit/test_auth_config.py`, `tests/db/test_auth_guards.py`).

## Settings and secrets

| Name | Kind | Needed in |
| --- | --- | --- |
| `magic_link_secret` | secret file, 32+ characters | all (generated locally by `just init-secrets`) |
| `session_secret` | secret file, 32+ characters | all (generated locally) |
| `redis_url` | secret file | staging, production |
| `smtp_password` | secret file | staging, production |
| `PATHCREATORS_AUTH_PUBLIC_BASE_URL` | env, `https://…` | staging, production (locally `http://127.0.0.1:$PC_WEB_PORT`) |
| `PATHCREATORS_SMTP_HOST`, `_SMTP_PORT`, `_SMTP_USERNAME`, `_SMTP_STARTTLS` or `_SMTP_SSL` | env | staging, production (locally Mailpit) |
| `PATHCREATORS_EMAIL_FROM_ADDRESS`, `_EMAIL_FROM_NAME` | env | staging, production |

| `PATHCREATORS_TRUSTED_PROXY_CIDRS` | env, e.g. `10.244.0.0/16` | staging, production |
| `PATHCREATORS_ENVIRONMENT` | env, `staging` / `production` | must be set on Kubernetes |

The API refuses to start in staging or production without the secrets, with an `http://`
public URL, with insecure cookies, with the dev login on, without trusted proxies, with the
default SMTP host or from-address, or with an SMTP password over an unencrypted connection.
On Kubernetes it also refuses to start when `PATHCREATORS_ENVIRONMENT` is unset. Failed
sends are logged at error level (`email.send_failed`) and counted (`EmailService.failures`,
`on_failure` hook for a metrics counter).

## Housekeeping

`uv run python -m pathcreators.security.auth purge` deletes expired sessions and sign-in
emails that expired more than a day ago (`maintenance.purge_expired`). The worker runs it
hourly (job `auth.purge_expired`, E05.S3).
