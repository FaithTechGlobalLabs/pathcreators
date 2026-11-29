# Sign-in, guards and roles for feature developers

PathCreators has its own accounts: people sign in with an email link or a 6-digit code
([ADR-006](../adr/ADR-006-own-sign-in.md)). The full design, limits and settings are in
[`backend/src/pathcreators/security/auth/README.md`](../../backend/src/pathcreators/security/auth/README.md).
This page is what you need to protect your own feature.

## Backend: guards

Guards are FastAPI dependencies in `pathcreators.security.auth.dependencies`:

| Use | Gives | Fails with |
| --- | --- | --- |
| `user: CurrentUser` | the signed-in `Principal` | 401 `not_signed_in` |
| `user: OptionalUser` | the `Principal` or `None` | never |
| `Depends(require_role(Role.EVENT_MANAGER))` | someone with the role for every event | 403 `forbidden` |
| `Depends(require_event_role(Role.LEADER))` | someone with the role in the event named by the `event_id` path parameter | 403 `forbidden`, 404 for a bad id |

- Admins pass every role check. Builders and leaders are also participants.
- Every guard checks the CSRF token on POST, PUT, PATCH and DELETE. A public route that changes
  state adds `dependencies=[Depends(csrf_protect)]`.
- Team roles (participant, builder, leader per event) come from an `EventRoleSource` that the
  teams feature registers (`domain/teams/roles.py`, hook in `security/auth/roles.py`); event
  managers and admins are granted with `python -m pathcreators.domain.users grant`.
  - Any team member is a `participant` of the event, and the team leader is also `leader`,
    from the moment the team is registered.
  - **`builder` needs an approved team.** A member marked as a builder only gets the
    `builder` role once an event manager approves the team (E05.S4). On a pending team the
    flag shows on the team page but grants nothing, so `require_event_role(Role.BUILDER)`
    (installer, builder tokens, gateway access) refuses them. Any team role that unlocks
    gateway access must follow the same rule.
  - A withdrawn team gives nobody a role.
- The web app's role hints only hide links. **The API is the authority**: check event scope in
  every endpoint (an event manager of one event sees the console, but may act only on theirs).

## Frontend: `handle.auth` and the session

Declare who may open a page on the route itself:

```tsx
// src/features/events/routes.tsx
import type { AuthHandle } from '../../app/auth/guards'

export const routes: RouteObject[] = [
  { path: 'events', element: <Events />, handle: { auth: {} } satisfies AuthHandle },        // signed in
  { path: 'events/new', element: <NewEvent />, handle: { auth: { roles: ['event-manager'] } } },
]
```

- A route with `handle.auth` is wrapped in `RequireAuth`: signed-out people go to
  `/sign-in?next=<page>` and come back after signing in; people without the role see
  "You can't open this page".
- A page a nav item points at also takes that item's `roles` (`nav.ts`), so a hidden link is
  also a closed page. Routes with neither stay public.
- Lazy routes (`lazy: () => import(...)`) are guarded once they load. The object form of `lazy`
  is refused for guarded routes, and a guarded layout route without a page still guards its
  children.
- `useSession()` / `useCurrentUser()` (from `src/app/auth/session.ts`) give the signed-in
  person. Send every state change with `sendJson(client, 'POST', url, body)`: it adds the CSRF
  token and retries once if the token went stale.
- The Creator device flow (E06.S1) uses the same pieces, with one difference: the approval
  page `/device` checks the session itself (`useSession`, then `<Navigate>` to sign-in)
  instead of `handle: { auth: {} }`, because the guard's redirect drops the `#code=…` in the
  link; the page keeps the code in `sessionStorage` until the person is back. It sends the
  approval with `sendJson`, and the API side depends on `require_user` as usual.

## Dev-only local login

Start the stack with `PATHCREATORS_AUTH_DEV_LOGIN_ENABLED=true just up` and the sign-in page
shows **Developer sign-in**: sign in as any address without an email. It only works when the
environment is `local` and the public URL is `http://127.0.0.1` or `http://localhost`;
anywhere else the API refuses to start, and the endpoint answers 404 regardless.

Without it, sign in for real: the email lands in Mailpit (<http://127.0.0.1:58026>).

## Housekeeping

`python -m pathcreators.security.auth purge` deletes expired sessions and old sign-in emails.
It becomes a periodic job when the job runner lands (E05.S3).
