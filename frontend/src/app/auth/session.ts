import { QueryClient, useQuery } from '@tanstack/react-query'

import type { Schemas } from '../../api/client'

/**
 * The signed-in person, as the API sees them (`GET /api/auth/session`), and the one way to
 * send a state-changing request: `sendJson` adds the CSRF token every POST/PUT/PATCH/DELETE
 * needs. Features import from here; nothing else needs to know about cookies or CSRF.
 */

export type EventRole = Schemas['EventRoleOut']
/** Platform-wide `roles` come most powerful first: admin, event-manager, ..., participant. */
export type SessionUser = Schemas['UserOut']
/** `dev_login`: the dev-only local login is switched on (local development). */
export type SessionState = Schemas['SessionOut']

export const SESSION_QUERY_KEY = ['auth', 'session'] as const

/**
 * What the API says went wrong: a stable `code` and plain words, plus `fields` (`{field:
 * message}`) when the problem is about particular form fields.
 */
export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly fields: Readonly<Record<string, string>>

  constructor(
    status: number,
    code: string,
    message: string,
    fields: Readonly<Record<string, string>> = {},
  ) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.fields = fields
  }
}

interface ProblemBody {
  detail?: { code?: string; message?: string; fields?: unknown } | string
}

/** `{field: message}` from a problem body, keeping only string messages. */
export function fieldMessages(value: unknown): Record<string, string> {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return {}
  return Object.fromEntries(
    Object.entries(value).filter(
      (entry): entry is [string, string] => typeof entry[1] === 'string',
    ),
  )
}

async function toApiError(response: Response): Promise<ApiError> {
  let body: ProblemBody = {}
  try {
    body = (await response.json()) as ProblemBody
  } catch {
    // Not JSON (a proxy error page, say): fall back to the status.
  }
  const detail = typeof body.detail === 'object' ? body.detail : undefined
  return new ApiError(
    response.status,
    detail?.code ?? `http_${response.status}`,
    detail?.message ?? `Request failed with status ${response.status}`,
    fieldMessages(detail?.fields),
  )
}

function isSessionState(value: unknown): value is SessionState {
  return (
    typeof value === 'object' &&
    value !== null &&
    typeof (value as SessionState).authenticated === 'boolean' &&
    typeof (value as SessionState).csrf_token === 'string'
  )
}

export async function fetchSession(): Promise<SessionState> {
  const response = await fetch('/api/auth/session', {
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) throw await toApiError(response)
  const body: unknown = await response.json()
  if (!isSessionState(body)) throw new ApiError(500, 'bad_session', 'Unexpected session answer')
  return body
}

export function useSession() {
  return useQuery({
    queryKey: SESSION_QUERY_KEY,
    queryFn: fetchSession,
    staleTime: 60_000,
    retry: 1,
  })
}

/** The signed-in user, or null while loading, when signed out, or if the check failed. */
export function useCurrentUser(): SessionUser | null {
  return useSession().data?.user ?? null
}

type Method = 'POST' | 'PUT' | 'PATCH' | 'DELETE'

async function csrfToken(client: QueryClient, fresh = false): Promise<string> {
  if (fresh) {
    const session = await fetchSession()
    client.setQueryData(SESSION_QUERY_KEY, session)
    return session.csrf_token
  }
  // The cached session if we have one (useSession keeps it fresh), else fetch it once.
  const session = await client.query({
    queryKey: SESSION_QUERY_KEY,
    queryFn: fetchSession,
    staleTime: 'static',
  })
  return session.csrf_token
}

/**
 * Send JSON with the CSRF token, and return the JSON answer. Throws `ApiError`.
 * If the token was stale (the session changed in another tab), it fetches a fresh one and
 * tries once more. Answers that carry a new session (sign-in, sign-out) update the cache.
 * `newSession` (sign-in): the answer starts a new session, so everything cached for the
 * previous account is dropped first (`startNewSession`).
 */
export async function sendJson<T>(
  client: QueryClient,
  method: Method,
  url: string,
  body?: unknown,
  {
    updateSession = true,
    newSession = false,
  }: { updateSession?: boolean; newSession?: boolean } = {},
): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    const response = await fetch(url, {
      method,
      credentials: 'same-origin',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        'X-CSRF-Token': await csrfToken(client, attempt > 0),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
    if (response.ok) {
      const result = (await response.json()) as T
      if (newSession && isSessionState(result)) startNewSession(client, result)
      else if (updateSession && isSessionState(result)) {
        client.setQueryData(SESSION_QUERY_KEY, result)
      }
      return result
    }
    const error = await toApiError(response)
    if (error.code === 'csrf_failed' && attempt === 0) continue
    if (error.status === 401) void client.invalidateQueries({ queryKey: SESSION_QUERY_KEY })
    throw error
  }
}

/**
 * The account in this browser changed (any sign-in, or sign-out): drop every cached answer, so
 * nothing the previous account could see stays in memory, then keep the new session.
 */
export function startNewSession(client: QueryClient, session: SessionState) {
  client.clear()
  client.setQueryData(SESSION_QUERY_KEY, session)
}

/**
 * localStorage keys that start with this belong to whoever is using this browser and are
 * removed when they sign out (`clearUntilSignOut`). A feature that keeps something that must
 * not outlive the session names its key `${UNTIL_SIGN_OUT_PREFIX}<name>`.
 */
export const UNTIL_SIGN_OUT_PREFIX = 'pathcreators-until-sign-out:'

export function clearUntilSignOut() {
  try {
    const keys: string[] = []
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i)
      if (key?.startsWith(UNTIL_SIGN_OUT_PREFIX)) keys.push(key)
    }
    for (const key of keys) localStorage.removeItem(key)
  } catch {
    // Storage blocked: nothing was kept.
  }
}

export function createQueryClient() {
  return new QueryClient({ defaultOptions: { queries: { retry: 1, staleTime: 5_000 } } })
}
