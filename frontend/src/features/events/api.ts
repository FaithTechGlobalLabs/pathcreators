import { useQuery, type QueryClient } from '@tanstack/react-query'

import type { Schemas } from '../../api/client'
import { ApiError, fieldMessages, sendJson } from '../../app/auth/session'

/** An event as the API returns it, with its capacity estimate (EVT-02). */
export type EventItem = Schemas['EventOut']
export type EventInput = Schemas['EventIn']
export type EventChanges = Schemas['EventPatch']
export type Capacity = Schemas['CapacityOut']
export type CapacityCheck = Schemas['CapacityCheckOut']
/** The teams registered for an event, as its managers see them (E05.S4). */
export type EventTeams = Schemas['EventTeamsOut']
export type EventTeam = Schemas['EventTeamOut']
export type Decision = 'approve' | 'reject'
/** Teams, their members and who is suspended (GW-08, E06.S4). */
export type EventAccess = Schemas['EventAccessOut']
export type TeamAccess = Schemas['TeamAccessOut']
export type MemberAccess = Schemas['MemberAccessOut']
export type AccessChange = Schemas['AccessChangeOut']

export const EVENTS_QUERY_KEY = ['events'] as const

export function eventQueryKey(id: string) {
  return ['events', id] as const
}

export function eventTeamsQueryKey(id: string) {
  return ['events', id, 'teams'] as const
}

export function eventAccessQueryKey(id: string) {
  return ['events', id, 'access'] as const
}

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

/** The events you manage, soonest first. */
export function useEvents() {
  return useQuery({
    queryKey: EVENTS_QUERY_KEY,
    queryFn: () => getJson<EventItem[]>('/api/events'),
  })
}

export function useEvent(id: string) {
  return useQuery({
    queryKey: eventQueryKey(id),
    queryFn: () => getJson<EventItem>(`/api/events/${encodeURIComponent(id)}`),
  })
}

/** What a new event starts with (the platform's default time zone). */
export function useEventDefaults() {
  return useQuery({
    queryKey: ['events', 'defaults'],
    queryFn: () => getJson<Schemas['EventDefaultsOut']>('/api/events/defaults'),
    staleTime: Infinity,
  })
}

export function createEvent(client: QueryClient, body: EventInput) {
  return sendJson<EventItem>(client, 'POST', '/api/events', body, { updateSession: false })
}

export function updateEvent(client: QueryClient, id: string, changes: EventChanges) {
  return sendJson<EventItem>(client, 'PATCH', `/api/events/${encodeURIComponent(id)}`, changes, {
    updateSession: false,
  })
}

/** Every team registered for the event, waiting ones first. */
export function useEventTeams(id: string) {
  return useQuery({
    queryKey: eventTeamsQueryKey(id),
    queryFn: () => getJson<EventTeams>(`/api/teams/events/${encodeURIComponent(id)}`),
  })
}

/** Approve or reject a team. A rejection needs a reason; the leader gets it by email. */
export function decideTeam(
  client: QueryClient,
  teamId: string,
  decision: Decision,
  reason: string,
) {
  const trimmed = reason.trim()
  return sendJson<EventTeam>(
    client,
    'POST',
    `/api/teams/${encodeURIComponent(teamId)}/${decision}`,
    { reason: trimmed === '' ? null : trimmed },
    { updateSession: false },
  )
}

function optional(reason: string): string | null {
  const trimmed = reason.trim()
  return trimmed === '' ? null : trimmed
}

/** Close AI access now (EVT-03). Answers the event as it now stands. */
export function closeWindow(client: QueryClient, eventId: string, reason: string) {
  return sendJson<EventItem>(
    client,
    'POST',
    `/api/events/${encodeURIComponent(eventId)}/window/close`,
    { reason: optional(reason) },
    { updateSession: false },
  )
}

/** Keep AI access open until `closesAt` (ISO), also after an early close (EVT-03). */
export function extendWindow(
  client: QueryClient,
  eventId: string,
  closesAt: string,
  reason: string,
) {
  return sendJson<EventItem>(
    client,
    'POST',
    `/api/events/${encodeURIComponent(eventId)}/window/extend`,
    { closes_at: closesAt, reason: optional(reason) },
    { updateSession: false },
  )
}

/** Every team with its members, and whose AI access is suspended. */
export function useEventAccess(id: string) {
  return useQuery({
    queryKey: eventAccessQueryKey(id),
    queryFn: () => getJson<EventAccess>(`/api/events/${encodeURIComponent(id)}/access`),
  })
}

/** Who a suspension is about: a whole team, or one person on it. */
export interface AccessTarget {
  eventId: string
  teamId: string
  userId?: string
}

function accessUrl({ eventId, teamId, userId }: AccessTarget, action: 'suspend' | 'restore') {
  const team = `/api/events/${encodeURIComponent(eventId)}/teams/${encodeURIComponent(teamId)}`
  return userId ? `${team}/members/${encodeURIComponent(userId)}/${action}` : `${team}/${action}`
}

/** Pause AI access for a team or one builder (GW-08). The reason is optional. */
export function suspendAccess(client: QueryClient, target: AccessTarget, reason: string) {
  return sendJson<AccessChange>(
    client,
    'POST',
    accessUrl(target, 'suspend'),
    { reason: optional(reason) },
    { updateSession: false },
  )
}

export function restoreAccess(client: QueryClient, target: AccessTarget) {
  return sendJson<AccessChange>(client, 'POST', accessUrl(target, 'restore'), undefined, {
    updateSession: false,
  })
}

/** Codes whose API message already says what happened and what to do (voice guide §4). */
const API_WORDS = new Set([
  'reason_required',
  'reason_too_long',
  'event_full',
  'event_ended',
  'team_withdrawn',
  'already_approved',
  'already_rejected',
  'window_not_open',
  'window_already_closed',
  'invalid_window',
  'team_not_found',
  'member_not_found',
])

const MESSAGES: Record<string, string> = {
  forbidden: "Your account can't do this. Ask a FaithTech admin if you think it should.",
  not_found: "We can't find that event. It may have been removed.",
  event_locked:
    "AI access for this event has opened, so its times, time zone and default budgets can't change any more.",
  not_signed_in: 'Your session has ended. Sign in again, then try once more.',
  csrf_failed: 'This page is out of date. Reload it, then try again.',
}

/** Plain words for whatever went wrong (voice guide §4). */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (API_WORDS.has(error.code)) return error.message
    if (error.code === 'invalid_event') {
      return `${error.message} Each one is marked below.`
    }
    return MESSAGES[error.code] ?? "This didn't work, and it's on our side. Try again in a minute."
  }
  return "We couldn't reach PathCreators. Check your internet connection, then try again."
}

/** The API's per-field messages from a failed save (empty for other failures). */
export function fieldProblems(error: unknown): Readonly<Record<string, string>> {
  return error instanceof ApiError ? error.fields : {}
}
