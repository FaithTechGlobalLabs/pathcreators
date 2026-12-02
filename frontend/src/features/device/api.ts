import { useQuery, type QueryClient } from '@tanstack/react-query'

import type { Schemas } from '../../api/client'
import { ApiError, sendJson } from '../../app/auth/session'

/** A pending `creator login`, as the approval page shows it (E06.S1). */
export type DeviceRequest = Schemas['DeviceRequestOut']
export type TeamChoice = Schemas['TeamChoiceOut']
export type Blocked = Schemas['BlockedOut']
export type Decision = Schemas['DecisionOut']
export type CreatorRelease = Schemas['ReleaseOut']

const quiet = { updateSession: false } as const

export function lookupRequest(client: QueryClient, userCode: string) {
  return sendJson<DeviceRequest>(
    client,
    'POST',
    '/api/creator/device/lookup',
    { user_code: userCode },
    quiet,
  )
}

export function approveRequest(client: QueryClient, userCode: string, teamId: string) {
  return sendJson<Decision>(
    client,
    'POST',
    '/api/creator/device/approve',
    { user_code: userCode, team_id: teamId },
    quiet,
  )
}

export function denyRequest(client: QueryClient, userCode: string) {
  return sendJson<Decision>(
    client,
    'POST',
    '/api/creator/device/deny',
    { user_code: userCode },
    quiet,
  )
}

/** The Creator release and its install commands (public; null fields when not ready). */
export function useCreatorRelease() {
  return useQuery({
    queryKey: ['creator', 'release'],
    queryFn: async (): Promise<CreatorRelease> => {
      const response = await fetch('/api/creator/release', {
        headers: { Accept: 'application/json' },
      })
      if (!response.ok) throw new ApiError(response.status, `http_${String(response.status)}`, '')
      return (await response.json()) as CreatorRelease
    },
    staleTime: 5 * 60 * 1000,
  })
}

/** Codes whose API message already says what happened and what to do. */
const API_WORDS = new Set([
  'code_not_found',
  'code_expired',
  'code_used',
  'not_a_builder',
  'too_many_attempts',
  'creator_sign_in_unavailable',
  'try_again_shortly',
])

export function deviceErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (API_WORDS.has(error.code)) return error.message
    if (error.code === 'not_signed_in')
      return 'Your session has ended. Sign in again, then try once more.'
    if (error.code === 'csrf_failed') return 'This page is out of date. Reload it, then try again.'
    return "This didn't work, and it's on our side. Try again in a minute."
  }
  return "We couldn't reach PathCreators. Check your internet connection, then try again."
}

/** XXXX-XXXX from whatever was typed, or null if it can't be a code. */
export function normaliseCode(value: string): string | null {
  const letters = value.toUpperCase().replace(/[\s-]/g, '')
  if (!/^[BCDFGHJKLMNPQRSTVWXZ]{8}$/.test(letters)) return null
  return `${letters.slice(0, 4)}-${letters.slice(4)}`
}

const PENDING_CODE_KEY = 'pathcreators-device-code'
const KEEP_MS = 15 * 60 * 1000

/** Keep the code from the link while the person signs in (this tab only, 15 minutes). */
export function rememberCode(code: string, now = Date.now()) {
  try {
    sessionStorage.setItem(PENDING_CODE_KEY, JSON.stringify({ code, until: now + KEEP_MS }))
  } catch {
    // Storage blocked: they can type the code instead.
  }
}

export function takeRememberedCode(now = Date.now()): string | null {
  try {
    const raw = sessionStorage.getItem(PENDING_CODE_KEY)
    sessionStorage.removeItem(PENDING_CODE_KEY)
    if (!raw) return null
    const value = JSON.parse(raw) as { code?: unknown; until?: unknown }
    if (typeof value.code === 'string' && typeof value.until === 'number' && value.until > now) {
      return normaliseCode(value.code)
    }
  } catch {
    // Not ours, or storage blocked.
  }
  return null
}

/**
 * One of your Creator sign-ins: a computer connected with a builder token (account page, T-16).
 * TODO(api): replace with `Schemas['SignInOut']` once the regenerated client from
 * ux/backend-apis (GET/DELETE /api/creator/sign-ins) is on main.
 */
export interface CreatorSignIn {
  id: string
  /** What Creator said it was, e.g. "Creator 0.3.0 on macOS". */
  client_name: string
  /** The computer's name as Creator reported it. */
  device_name: string | null
  team: { id: string; name: string; status: string }
  event_id: string
  event_name: string
  created_at: string
  /** The latest AI or design request seen with it (null: none recorded). */
  last_used_at: string | null
  /** When it stops working as the event stands now. */
  access_ends_at: string
  /** It works now (false once the event's access has ended). */
  active: boolean
}

export const SIGN_INS_KEY = ['creator', 'sign-ins'] as const

/** Your Creator sign-ins, newest first. */
export async function fetchSignIns(): Promise<CreatorSignIn[]> {
  const response = await fetch('/api/creator/sign-ins', {
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
  })
  // TODO(api): drop this once every server has the endpoint. Until then an API without the
  // route answers a bare 404 ("Not Found"): there is nothing to list.
  if (response.status === 404) return []
  if (!response.ok) throw new ApiError(response.status, `http_${String(response.status)}`, '')
  return ((await response.json()) as { sign_ins: CreatorSignIn[] }).sign_ins
}

/** Sign one computer out of Creator (every gateway drops its token at once). */
export async function revokeSignIn(client: QueryClient, id: string): Promise<CreatorSignIn[]> {
  const result = await sendJson<{ sign_ins: CreatorSignIn[] }>(
    client,
    'DELETE',
    `/api/creator/sign-ins/${encodeURIComponent(id)}`,
    undefined,
    quiet,
  )
  return result.sign_ins
}
