import { useQuery, type QueryClient } from '@tanstack/react-query'

import type { Schemas } from '../../api/client'
import { ApiError, fieldMessages, sendJson } from '../../app/auth/session'

/** An event as the API returns it, with its capacity estimate (EVT-02). */
export type EventItem = Schemas['EventOut']
export type EventInput = Schemas['EventIn']
export type EventChanges = Schemas['EventPatch']
export type Capacity = Schemas['CapacityOut']
export type CapacityCheck = Schemas['CapacityCheckOut']

export const EVENTS_QUERY_KEY = ['events'] as const

export function eventQueryKey(id: string) {
  return ['events', id] as const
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

const MESSAGES: Record<string, string> = {
  forbidden: "Your account can't do this. Ask a FaithTech admin if you think it should.",
  not_found: "We can't find that event. It may have been removed.",
  event_locked:
    "AI access for this event has opened, so its times, time zone and default budgets can't change any more.",
  not_signed_in: 'Your session has ended. Sign in again, then try once more.',
}

/** Plain words for whatever went wrong (voice guide §4). */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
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
