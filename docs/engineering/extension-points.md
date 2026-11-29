# Extension points

Many stories are built in parallel. To keep them from editing the same files, every place
where features plug in is **auto-registered**: you add a new file, and nothing central
changes. If you find yourself editing a list someone else also edits, stop and look here
first, or ask the orchestrator (see [dependencies.md](../plan/dependencies.md)).

| You want to add | Add this file | Contract | Picked up by |
| --- | --- | --- | --- |
| API endpoints | `backend/src/pathcreators/api/<feature>.py` or `api/<feature>/__init__.py` | module-level `router = APIRouter(prefix=..., tags=[...])` | `pathcreators.api.discover_routers()` in the app factory |
| Settings for a module | `backend/src/pathcreators/<feature>/settings.py` | `class XSettings(ModuleSettings)`, read with `get_settings(XSettings)` | `pathcreators.settings` |
| Database tables | `backend/src/pathcreators/<feature>/models.py` (or `models/`) | subclasses of `pathcreators.db.base.Base` | `pathcreators.db.registry.import_all_models()` (Alembic) |
| A reaction to a domain event (`team.approved`...) | `backend/src/pathcreators/<feature>/subscribers.py` (or `subscribers/`) | `@subscriber("team.approved", name="...")` on `async def (db, event)` | `pathcreators.outbox.load_subscribers()` before each dispatch ([outbox README](../../backend/src/pathcreators/outbox/README.md)) |
| A background job | `backend/src/pathcreators/<feature>/jobs.py` | `@job("name", every=…, retry=Retry(…))` on `async def (ctx, payload)` | `pathcreators.jobs.load_jobs()` in the worker ([jobs README](../../backend/src/pathcreators/jobs/README.md)) |
| A console overview section | `frontend/src/features/console/overview/<name>.tsx` (zone fe-console-shell) | `export const panel: ConsolePanel` with `area: 'overview'`; reads the chosen event with `useConsoleEvent()` | `frontend/src/features/console/registry.ts` |
| A migration | `backend/src/pathcreators/db/migrations/versions/*.py` | `just backend::migration "message"` | Alembic; `just db-check-heads` guards the single head |
| A web page | `frontend/src/features/<feature>/routes.tsx` | `export const routes: RouteObject[]` (paths relative to `/`) | `import.meta.glob` in `frontend/src/app/router.tsx` |
| A header nav link | `frontend/src/features/<feature>/nav.ts` | `export const nav: NavItem` (or `NavItem[]`): `id`, `label`, `to`, `order`, optional `end`, `roles` | `import.meta.glob` in `frontend/src/app/nav.ts` |
| A team-page section | `frontend/src/features/team-page/sections/<name>.tsx` | `export const section: TeamPageSection` | `frontend/src/features/team-page/registry.ts` |
| A console panel | `frontend/src/features/console/panels/<name>.tsx` | `export const panel: ConsolePanel` | `frontend/src/features/console/registry.ts` |
| A `creator` subcommand | `cli/cmd/<name>.go` | `func init() { register(newXCmd) }` | `cli/cmd/registry.go` |
| A `creator setup` step | `cli/internal/setup/steps/<name>.go` | type implementing `framework.Step`; `framework.Register(...)` in `init()` | `cli/internal/setup/framework` |
| A `creator doctor` check | `cli/internal/doctor/checks/<name>.go` | type implementing `framework.Check`; `framework.Register(...)` in `init()` | `cli/internal/doctor/framework` |
| Gateway request middleware (sightings, design usage...) | `backend/src/pathcreators/<feature>/gateway_middleware.py` | `def install(app: FastAPI) -> None`; a failing import stops the gateway from starting | `pathcreators.gateway.app.load_gateway_middlewares()` in `create_app` |
| Tools on the hosted PathCreators MCP server (`/design/mcp`) | `backend/src/pathcreators/<feature>/gateway_mcp.py` | `def open_tools(host: ToolHost) -> AbstractAsyncContextManager[ToolProvider]`; calls arrive with the gateway's `AccessGrant` and act for `grant.team_id` only; a module that fails to import or open, or reuses a tool name, is left out and logged (the gateway keeps serving) | `pathcreators.design_gateway.extensions.open_providers()` in the design gateway's lifespan |
| A secret | an entry at the end of `config/secrets.manifest.yaml` | name, purpose, environments, owner, local | `just check-secrets`, settings guard tests |

Each registry fails loudly on mistakes: a duplicate route path, section id, panel id, nav
id, step id or check id raises an error, and a broken router module stops the API from
starting.

**Backend folders must be packages.** Every folder under `backend/src/pathcreators/` that
holds Python code needs an `__init__.py`, and so does each parent folder. The top-level
packages from the zones (`domain/`, `security/`, `integrations/`, `gateway/`,
`orchestrator/`, `jobs/`) already exist; add your own `<area>/__init__.py` below them.
Discovery (`pathcreators.discovery`) raises `MissingInitError` naming the folder instead of
silently skipping it, and `tests/unit/test_discovery.py` checks the whole tree.

## Backend

### API routers

```python
# backend/src/pathcreators/api/events/__init__.py
from fastapi import APIRouter

router = APIRouter(prefix="/api/events", tags=["events"])

@router.get("")
async def list_events() -> list[dict[str, str]]:
    return []
```

Every direct submodule of `pathcreators.api` is imported in name order and its `router` is
included. Modules starting with `_` are skipped. Feature logic lives in its own package
(for example `pathcreators/domain/events/`); the router module stays thin.

Dependencies you will want: `pathcreators.db.session.get_session` (an `AsyncSession` per
request) and `get_database`.

### Per-module settings

Core settings (`pathcreators/settings.py`) are owned by the skeleton. A feature declares its
own class instead of editing them:

```python
# backend/src/pathcreators/integrations/github/settings.py
from pydantic import SecretStr
from pathcreators.settings import ModuleSettings

class GitHubSettings(ModuleSettings):
    github_app_id: str | None = None                 # .secrets/github_app_id
    github_app_private_key: SecretStr | None = None  # .secrets/github_app_private_key
    github_api_timeout_seconds: float = 10.0         # env PATHCREATORS_GITHUB_API_TIMEOUT_SECONDS
```

- A field's name is its secret file name and, upper-cased with the `PATHCREATORS_` prefix,
  its environment variable. Prefix fields with your module name.
- Use `SecretStr` for secrets, so values never show in logs or reprs.
- `tests/unit/test_settings_registry.py` fails if two modules declare the same field, or if
  a `SecretStr` field is missing from `config/secrets.manifest.yaml`.

### Models and migrations

Put models in `<feature>/models.py`, using `UUIDPrimaryKey` and `Timestamps` from
`pathcreators.db.base`. Then run `just up` (or have a database in `.secrets/database_url`)
and `just backend::migration "add events"`. Review the generated file. On rebase, point
your migration's `down_revision` at the current head on `main`; `just db-check-heads` and
`test_models_match_migrations` catch mistakes.

## Frontend

### Routes

```tsx
// frontend/src/features/events/routes.tsx
import type { RouteObject } from 'react-router'
import { EventsPage } from './EventsPage'

export const routes: RouteObject[] = [{ path: 'events', element: <EventsPage /> }]
```

All `src/features/*/routes.tsx` files are loaded with `import.meta.glob` and placed inside
the app shell. Two features declaring the same top-level path is an error. The health page
currently owns the index route (`/`).

### Header navigation

```ts
// frontend/src/features/events/nav.ts
import type { NavItem } from '../../app/nav'

export const nav: NavItem = { id: 'events', label: 'Events', to: '/events', order: 20 }
```

A route does not add a link by itself; add `nav.ts` when the page should be in the header.
Links are sorted by `order`, then `id` (Status is 0, Console is 50). Use `import type` so
the feature does not import the shell at runtime. `roles` (for example
`['event-manager']`) is a visibility hint for later: every item is shown until sign-in and
roles land in E04, which will filter on it. You never edit `AppLayout.tsx`.

### Team-page sections and console panels

```tsx
// frontend/src/features/team-page/sections/install-claude.tsx
import type { TeamPageSection } from '../registry'

function InstallClaude({ teamId }: { teamId: string }) {
  return <p>…</p>
}

export const section: TeamPageSection = {
  id: 'install-claude',
  title: 'Install Claude Code',
  order: 30,
  Component: InstallClaude,
}
```

Panels work the same way in `features/console/panels/` with `export const panel:
ConsolePanel` (the component takes no props). Sort with `order`, leaving gaps (10, 20, 30)
so others can slot in. Tests next to a section (`sections/x.test.tsx`) are ignored by the
registry, and so are helper files whose name starts with `_` (`sections/_shared.tsx`). A
file that exports neither is skipped with a console warning in development instead of
breaking the app. The shared rules live in `frontend/src/lib/registry.ts`.

## CLI (Creator)

Subcommands, setup steps and doctor checks each live in one file and register from
`init()`. `cli/main.go` imports the steps and checks packages once, so a new file is all you
need. See the package docs in `cli/internal/setup/steps/doc.go` and
`cli/internal/doctor/checks/doc.go`.

- **Setup steps** must be reversible (NFR-03, INS-07): `Check`, `Apply` and `Undo` are all
  safe to run twice, and `creator setup --undo` runs every `Undo` in reverse order.
- **Doctor checks** never change anything. They return OK, Warn or Fail with a plain
  message and a `Fix` hint.
- Write messages for someone who has never used a terminal (NFR-08).
