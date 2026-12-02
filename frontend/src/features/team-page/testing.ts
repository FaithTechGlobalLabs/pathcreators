/** Test helpers for the team page. Not used by the app. */
import { vi } from 'vitest'

import type { Team } from '../teams/api'

/**
 * Stub `fetch`: the team itself for `GET /api/teams/<id>`, and 404 for everything else (the
 * Overview's checklist, deploys and AI usage then stay out of the way).
 */
export function stubTeamOnly(team: Team) {
  const mock = vi.fn((input: RequestInfo | URL) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
    const path = new URL(url, 'http://localhost').pathname
    const found = path === `/api/teams/${team.id}`
    return Promise.resolve(
      new Response(JSON.stringify(found ? team : { detail: 'Not Found' }), {
        status: found ? 200 : 404,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
  })
  vi.stubGlobal('fetch', mock)
  return mock
}
