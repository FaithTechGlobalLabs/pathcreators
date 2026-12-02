import { useQuery, type QueryClient } from '@tanstack/react-query'

import type { Schemas } from '../../api/client'
import { ApiError, fieldMessages, sendJson } from '../../app/auth/session'
import type { BadgeVariantProps } from '../../components/ui/badge-variants'

/**
 * Help requests (E11.S2, TBX-04, INS-10): the team page's **Get help** and the event managers'
 * help inbox on the console. Backend: `backend/src/pathcreators/api/help.py`.
 */
export type MyHelpRequests = Schemas['MyHelpRequestsOut']
export type MyHelpRequest = Schemas['MyHelpRequestOut']
export type HelpCreated = Schemas['HelpRequestCreatedOut']
export type Inbox = Schemas['InboxOut']
export type InboxItem = Schemas['InboxItemOut']
export type HelpDetail = Schemas['HelpRequestDetailOut']
export type HelpUpdate = Schemas['HelpRequestUpdateIn']
export type HelpStatus = InboxItem['status']
export type Person = Schemas['PersonOut']

/** Matches the server's limits. */
export const MESSAGE_MAX = 2000
export const NOTE_MAX = 500
/** The team page looks again this often while a request is still open, so updates show up. */
export const MINE_POLL_MS = 30_000
/** The inbox looks for new requests this often. */
export const INBOX_POLL_MS = 20_000

export function myHelpQueryKey(teamId: string) {
  return ['help', 'team', teamId, 'mine'] as const
}

export function inboxQueryKey(eventId: string, status: HelpStatus | 'all') {
  return ['help', 'event', eventId, status] as const
}

export function detailQueryKey(id: string) {
  return ['help', 'request', id] as const
}

const quiet = { updateSession: false } as const

export async function getJson<T>(url: string): Promise<T> {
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

export const noRetryOn4xx = (count: number, error: unknown) =>
  !(error instanceof ApiError && error.status < 500) && count < 1

/** Your requests for this team. Refreshes while one is still open or being worked on. */
export function useMyHelpRequests(teamId: string, enabled: boolean) {
  return useQuery({
    queryKey: myHelpQueryKey(teamId),
    queryFn: () => getJson<MyHelpRequests>(`/api/help/teams/${encodeURIComponent(teamId)}/mine`),
    enabled: enabled && teamId !== '',
    retry: noRetryOn4xx,
    refetchInterval: (query) =>
      query.state.data?.requests.some((r) => r.status !== 'resolved') ? MINE_POLL_MS : false,
  })
}

export async function askForHelp(
  client: QueryClient,
  teamId: string,
  message: string,
): Promise<HelpCreated> {
  const created = await sendJson<HelpCreated>(
    client,
    'POST',
    `/api/help/teams/${encodeURIComponent(teamId)}`,
    { message: message.trim() || null },
    quiet,
  )
  // Yours, the team's list and the team's count.
  void client.invalidateQueries({ queryKey: ['help', 'team', teamId] })
  return created
}

/** The help inbox for one event, optionally one status. */
export function useInbox(eventId: string, status: HelpStatus | 'all') {
  const query = status === 'all' ? '' : `?status=${encodeURIComponent(status)}`
  return useQuery({
    queryKey: inboxQueryKey(eventId, status),
    queryFn: () => getJson<Inbox>(`/api/help/events/${encodeURIComponent(eventId)}${query}`),
    enabled: eventId !== '',
    retry: noRetryOn4xx,
    refetchInterval: INBOX_POLL_MS,
  })
}

/** One request with its team context and doctor report (loaded when the manager opens it). */
export function useHelpDetail(id: string, enabled: boolean) {
  return useQuery({
    queryKey: detailQueryKey(id),
    queryFn: () => getJson<HelpDetail>(`/api/help/requests/${encodeURIComponent(id)}`),
    enabled,
    retry: noRetryOn4xx,
  })
}

export async function updateHelpRequest(
  client: QueryClient,
  id: string,
  change: HelpUpdate,
): Promise<HelpDetail> {
  const updated = await sendJson<HelpDetail>(
    client,
    'PATCH',
    `/api/help/requests/${encodeURIComponent(id)}`,
    change,
    quiet,
  )
  client.setQueryData(detailQueryKey(id), updated)
  void client.invalidateQueries({ queryKey: ['help', 'event'] })
  return updated
}

type BadgeVariant = NonNullable<BadgeVariantProps['variant']>

export const STATUS: Record<HelpStatus, { label: string; variant: BadgeVariant }> = {
  open: { label: 'Open', variant: 'warning' },
  in_progress: { label: 'In progress', variant: 'info' },
  resolved: { label: 'Resolved', variant: 'success' },
}

/** What the member sees about where their request is, in a sentence. */
export function statusSentence(request: Pick<MyHelpRequest, 'status' | 'handled_by'>): string {
  const who = request.handled_by?.display_name
  switch (request.status) {
    case 'open':
      return "Your event's organizers have it. Nobody has picked it up yet."
    case 'in_progress':
      return who ? `${who} is looking at it.` : 'An organizer is looking at it.'
    case 'resolved':
      return who ? `${who} marked it as resolved.` : 'An organizer marked it as resolved.'
  }
}

export const CATCH_ALL = "This didn't work, and it's on our side. Try again in a minute."

/** Plain words for whatever went wrong (the API's own messages are already plain). */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === 'forbidden' || error.status === 403) {
      return "Your account can't manage this event. Ask a FaithTech admin if you think it should."
    }
    if (error.code === 'not_signed_in') {
      return 'Your session has ended. Sign in again, then try once more.'
    }
    if (error.code === 'csrf_failed') return 'This page is out of date. Reload it, then try again.'
    if (error.code.startsWith('http_')) return CATCH_ALL
    return error.message
  }
  return "We couldn't reach PathCreators. Check your internet connection, then try again."
}

/** `Sun 10 Mar, 18:05` in the event's time zone. */
export function formatWhen(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat('en-GB', {
    timeZone,
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  }).format(new Date(iso))
}
