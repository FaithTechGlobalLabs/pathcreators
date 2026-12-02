# Creator sign-in and builder tokens (E06.S1)

Zone `be-device-auth`. Covers INS-01, INS-02, INS-09 (checksums + signature), GW-01 and
TBX-02 with the CLI (`cli/cmd/login.go` …) and the web app (`frontend/src/features/device/`,
`frontend/src/features/team-page/sections/install-claude.tsx`).

## The flow (RFC 8628, riding on the web session as ADR-006 says)

```
creator login ──POST /api/creator/device/code──▶  device_code (secret), user_code WDJB-MJHT,
     │                                             verification_uri(_complete)
     │ opens http(s)://<host>/device#code=WDJB-MJHT
     │                         browser (signed in with the email link/code, E04.S1)
     │                           POST /api/creator/device/lookup   → client, device, network
     │                           POST /api/creator/device/approve  {user_code, team_id}
     └─POST /api/creator/device/token every `interval` s ──▶ authorization_pending … then
                                                           {access_token: pcb_…, team, event}
```

* Errors on the token endpoint are RFC 8628 §3.5: `authorization_pending`, `slow_down` (the
  poll came more than 1 s early; the interval grows by 5 s, up to 60), `access_denied`,
  `expired_token` (10 minutes), `invalid_grant` (unknown or already used), `invalid_client`.
* The token is only created when Creator collects it, so it is never stored in clear, and
  the approver's right to it is checked again then (a team rejected in between gets nothing).
* **Who may approve:** a builder on an approved team whose event window closed less than the
  grace period ago, the same rule as the `builder` role. Everyone else sees why
  (`blocked[].reason`: `team_pending`, `team_rejected`, `not_builder`, `event_over`).
* **Phishing:** the page shows the code to compare with the terminal, the client and the
  computer name Creator reported, whether the request came from the browser's network
  (keyed hash of the IP, never the IP), and needs an explicit "I started this myself" tick
  before Approve. Deny is always one click. Codes travel in the URL fragment, never in logs.
* **Rate limits** (Redis, per hour; configuration): 300 starts per IP, 6000 token polls per
  IP, 30 code look-ups per signed-in person and 300 per IP; per request, `slow_down`.
* The page shows only Creator's own `Creator <version> on <OS> (<arch>)` (anything else reads
  "Creator (unrecognised version)") and the computer name stripped to plain characters,
  labelled as reported by the computer.
* The per-builder token limit is race-safe: issuing locks the builder's membership row.

## Builder tokens

* `pcb_` + 256 random bits. Stored as HMAC-SHA-256 keyed with `builder_token_pepper`
  (`builder_tokens.token_hash`), scoped to builder + team + event.
* Work until the event's **current** `window_closes_at` + `builder_token_grace_seconds` (1 hour),
  worked out at every check, so extending or moving the window needs no new sign-in.
  `expires_at` is only a hard cap: event end (or window close, if later) + 1 day, as of issue.
* A disabled account's tokens stop working at once.
* Revoked on `creator logout`, when a builder signs in on a 6th computer (oldest retired),
  and by the outbox subscriber (`subscribers.py`) on `team.rejected`, `team.withdrawn`,
  `team.member_left`, `team.member_removed` and `team.builder_changed` (`is_builder: false`).
  By hand: `python -m pathcreators.security.device revoke --team <id> [--user <email>]`.
* **Your connected computers (X-10)**, for the account page, with the web session:
  `GET /api/creator/sign-ins` lists your tokens that aren't revoked or past their hard cap,
  newest first: client and computer name, team, event, `created_at`, `last_used_at` (the latest
  AI usage record or token sighting the gateways already keep; no write per request),
  `access_ends_at` and `active`. `DELETE /api/creator/sign-ins/{id}` signs one out
  (`signed_out`, audited with `via: web`), locking the account row then the token (the
  revocation lock order) and announcing it after the commit, so every gateway replica drops it at
  once; it answers the sign-ins left. Someone else's id, or an unknown one, is 404; one already
  signed out changes nothing. CSRF applies (cookie route).
* Issues and revocations are in the audit log (`builder_token.issued` / `.revoked`,
  `creator_sign_in.approved` / `.denied`); details never hold a token.

### For the gateway (E06.S2)

```python
from pathcreators.security.device.lookup import builder_token_verifier

pipeline = standard_pipeline(tokens=builder_token_verifier(database.session), ...)
```

`verify(token)` → `TokenClaims(token_id, builder_id, team_id, event_id)` or `None`. Lookup by
keyed digest + `hmac.compare_digest`; revoked, expired (current window + grace, or hard cap)
and disabled-account tokens never match; good answers
are cached 10 s per process (`PATHCREATORS_BUILDER_TOKEN_CACHE_SECONDS`), failures never.
`builder_token_verifier` raises `DeviceAuthConfigError` without a usable pepper.

## Downloads

`creator_release_dir` holds `SHA256SUMS` (first line `version <v>`), `SHA256SUMS.sig` (RSA
PKCS#1 v1.5 / SHA-256), the binaries `creator_<os>_<arch>[.exe]`, the archives and the two
install scripts (`cli/release/build-local.sh` makes one in `.run/creator-release`). Only files
listed in `SHA256SUMS` are served. The scripts get the public address (`auth_public_base_url`),
the version they must receive (`creator_release_version`, or the folder's signed version) and
the RSA public key (`creator_signing_public_key`, from configuration: it is the trust root)
filled in; without a key of 3072 bits or more, or if the folder holds another version than the
pinned one, they are not served. `GET /api/creator/release` gives the team page the commands;
`GET /api/creator/signing-key.pem` the key, for checking by hand.

`creator_release_dir` may instead be the release pipeline's storage root (E14.S4): `channel.json`
(`{"version": "<v>"}`, written last) and one folder per version, `<v>/creator/` and
`<v>/plugin/`. The API serves `<root>/<pinned or channel version>/creator`, and the plugin
channel (`PATHCREATORS_CREATOR_PLUGIN_DIR`, the same root) comes from the pinned version's folder
when it has one, else from the version `channel.json` points at. An upload
that stops halfway never moves the pointer, so the previous version keeps being served, and one
pointer write switches Creator and the plugin together.

## Settings

| Name | Default | Meaning |
| --- | --- | --- |
| `builder_token_pepper` (secret file) | — | required in staging/production (the API refuses to start) |
| `PATHCREATORS_DEVICE_CODE_TTL_SECONDS` | 600 | how long a `creator login` waits |
| `PATHCREATORS_DEVICE_POLL_INTERVAL_SECONDS` | 5 | RFC 8628 `interval` |
| `PATHCREATORS_DEVICE_START_LIMIT_PER_IP` | 300 | per hour |
| `PATHCREATORS_DEVICE_VERIFY_LIMIT_PER_USER` / `_PER_IP` | 30 / 300 | per hour |
| `PATHCREATORS_BUILDER_TOKEN_GRACE_SECONDS` | 3600 | after the window closes |
| `PATHCREATORS_BUILDER_TOKEN_HARD_CAP_SECONDS` | 86400 | after the event ends: never later |
| `PATHCREATORS_DEVICE_POLL_LIMIT_PER_IP` | 6000 | token polls per hour |
| `PATHCREATORS_BUILDER_TOKENS_PER_BUILDER` | 5 | computers per builder per team |
| `PATHCREATORS_BUILDER_TOKEN_CACHE_SECONDS` | 10 | gateway cache of good answers |
| `PATHCREATORS_CREATOR_RELEASE_DIR` | `.run/creator-release` | the release folder, or the pipeline's storage root |
| `PATHCREATORS_CREATOR_SIGNING_PUBLIC_KEY` | — | RSA public key (PEM or base64 DER) |
| `PATHCREATORS_CREATOR_RELEASE_VERSION` | — | the version scripts must get (optional; unset follows `channel.json`) |

Housekeeping: each new sign-in deletes requests that expired more than a day ago.
