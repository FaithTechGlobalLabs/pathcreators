import { useQuery } from '@tanstack/react-query'

import type { Schemas } from '../../api/client'
import { ApiError, fieldMessages, type SessionUser } from '../../app/auth/session'

/**
 * What the signed-in home page shows: `GET /api/me/home` (`HomeOut`, backend
 * `pathcreators/home`), one read that is role-aware and ETag-cached. Managers' events also get
 * their active alert count, which `HomeOut` doesn't carry: one read per live or upcoming event,
 * for the first few only.
 */

export type HomeRole = Schemas['HomeOut']['role']
export type EventPhase = Schemas['EventPhase']
export type NextAction = Schemas['NextActionOut']
export type HomeStatusStrip = Schemas['HomeStatusOut']
export type HomeTeam = Schemas['HomeTeamOut']

export type HomeManagedEvent = Schemas['HomeManagedEventOut'] & {
  /** Active alerts, from `GET /api/alerts/events/{id}`; null when not read or it failed. */
  alerts: number | null
}

export interface HomeData extends Omit<Schemas['HomeOut'], 'managed_events'> {
  managed_events: HomeManagedEvent[] | null
}

export const HOME_QUERY_KEY = ['home'] as const

async function getJson<T>(url: string): Promise<T> {
  const response = await fetch(url, {
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) {
    let code = `http_${String(response.status)}`
    let message = `Request failed with status ${String(response.status)}`
    let fields: Record<string, string> = {}
    try {
      const body = (await response.json()) as {
        detail?: { code?: string; message?: string; fields?: unknown }
      }
      code = body.detail?.code ?? code
      message = body.detail?.message ?? message
      fields = fieldMessages(body.detail?.fields)
    } catch {
      // Not JSON: keep the status.
    }
    throw new ApiError(response.status, code, message, fields)
  }
  return (await response.json()) as T
}

/** A part of the page that failed to load is left out, not the whole page. */
async function optional<T>(load: Promise<T>): Promise<T | null> {
  try {
    return await load
  } catch {
    return null
  }
}

/** At most this many live or upcoming events get their alerts read (one read each). */
const MAX_ALERTED_EVENTS = 6

async function withAlerts(
  event: Schemas['HomeManagedEventOut'],
  read: boolean,
): Promise<HomeManagedEvent> {
  if (!read) return { ...event, alerts: null }
  const alerts = await optional(
    getJson<Schemas['EventAlertsOut']>(`/api/alerts/events/${encodeURIComponent(event.id)}`),
  )
  return { ...event, alerts: alerts ? alerts.alerts.filter((a) => a.active).length : null }
}

/** `GET /api/me/home`, plus each current managed event's active alerts. */
export async function fetchHome(): Promise<HomeData> {
  const home = await getJson<Schemas['HomeOut']>('/api/me/home')
  if (home.managed_events === null) return { ...home, managed_events: null }
  let alerted = 0
  const managed = await Promise.all(
    home.managed_events.map((event) => {
      const read =
        event.phase !== 'past' && event.status !== 'ended' && alerted < MAX_ALERTED_EVENTS
      if (read) alerted += 1
      return withAlerts(event, read)
    }),
  )
  return { ...home, managed_events: managed }
}

/**
 * The home dashboard's data, for the signed-in person. The shell reads it too (the role under
 * your name, the console's "needs you" count), from the same cache entry; only the home page
 * keeps it fresh while open (`poll`).
 */
export function useHome(user: SessionUser | null, { poll = false }: { poll?: boolean } = {}) {
  return useQuery({
    queryKey: [...HOME_QUERY_KEY, user?.id ?? 'nobody'],
    queryFn: fetchHome,
    enabled: user !== null,
    staleTime: 15_000,
    refetchInterval: poll ? 60_000 : false,
  })
}

/** What needs a manager across their live and upcoming events: approvals plus open help. */
export function attentionTotal(data: HomeData | undefined): number {
  return (data?.managed_events ?? [])
    .filter((event) => event.phase !== 'past')
    .reduce((sum, event) => sum + event.counts.attention.total, 0)
}

/**
 * The events the home page shows a manager: live ones first (ending soonest), then upcoming
 * ones (starting soonest). Ended events stay on /events ("All events"), not here.
 */
export function currentEvents(events: readonly HomeManagedEvent[]): HomeManagedEvent[] {
  const time = (iso: string) => Date.parse(iso)
  const live = events
    .filter((e) => e.phase === 'live')
    .sort((a, b) => time(a.ends_at) - time(b.ends_at))
  const upcoming = events
    .filter((e) => e.phase === 'upcoming')
    .sort((a, b) => time(a.starts_at) - time(b.starts_at))
  return [...live, ...upcoming]
}
