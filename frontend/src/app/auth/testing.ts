/**
 * Test helpers for anything that renders the shell or talks to /api/auth. Not used by the app.
 */
import { vi } from 'vitest'

import type { SessionState, SessionUser } from './session'

export const CSRF = 'csrf-test-token'

export function makeUser(overrides: Partial<SessionUser> = {}): SessionUser {
  return {
    id: 'user-1',
    email: 'maya@example.org',
    display_name: 'Maya Cohen',
    roles: ['participant'],
    event_roles: [],
    ...overrides,
  }
}

export function signedIn(overrides: Partial<SessionUser> = {}): SessionState {
  return { authenticated: true, user: makeUser(overrides), csrf_token: CSRF, dev_login: false }
}

export const signedOut: SessionState = {
  authenticated: false,
  user: null,
  csrf_token: CSRF,
  dev_login: false,
}

export const healthy = {
  status: 'healthy',
  version: '0.1.0',
  environment: 'local',
  database: { status: 'connected', schema_revision: 'ee803f0a50a5', latency_ms: 1.2 },
}

export interface Reply {
  status?: number
  body: unknown
}

type Handler = (init: RequestInit | undefined, url: string) => Reply | Promise<Reply>

/**
 * Stub `fetch` by "METHOD /path". Unlisted GETs of /api/auth/session answer `session`, and
 * /api/health answers healthy; anything else is a 404. Returns the mock to inspect calls.
 */
export function stubApi(session: SessionState, routes: Record<string, Handler> = {}) {
  const mock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
    const path = new URL(url, 'http://localhost').pathname
    const method = (init?.method ?? 'GET').toUpperCase()
    const handler = routes[`${method} ${path}`]
    let reply: Reply
    if (handler) reply = await handler(init, url)
    else if (method === 'GET' && path === '/api/auth/session') reply = { body: session }
    else if (method === 'GET' && path === '/api/health') reply = { body: healthy }
    else reply = { status: 404, body: { detail: 'Not Found' } }
    return new Response(JSON.stringify(reply.body), {
      status: reply.status ?? 200,
      headers: { 'Content-Type': 'application/json' },
    })
  })
  vi.stubGlobal('fetch', mock)
  return mock
}

export function problem(status: number, code: string): Reply {
  return { status, body: { detail: { code, message: code } } }
}

/** The JSON body and headers of the n-th call to `path` on a `stubApi` mock. */
export function callTo(mock: ReturnType<typeof stubApi>, path: string, n = 0) {
  const calls = mock.mock.calls.filter(([input]) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
    return new URL(url, 'http://localhost').pathname === path
  })
  const init = calls[n]?.[1]
  return {
    count: calls.length,
    body: typeof init?.body === 'string' ? (JSON.parse(init.body) as unknown) : undefined,
    headers: new Headers(init?.headers),
  }
}
