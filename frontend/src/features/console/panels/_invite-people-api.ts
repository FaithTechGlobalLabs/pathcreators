import type { QueryClient } from '@tanstack/react-query'

import type { Schemas } from '../../../api/client'
import { ApiError, sendJson } from '../../../app/auth/session'
import { getJson } from './_ai-routing-api'

/** Invite links (X-8). A made link carries its `url` once; listed links never do. */
export type InviteLink = Schemas['InviteLinkOut']
export type MadeLink = Schemas['MadeInviteLinkOut']
export type InviteList = Schemas['InviteLinksOut']

export const INVITES_KEY = ['invites', 'list'] as const

export function invitesKey(eventId: string | undefined) {
  return [...INVITES_KEY, eventId ?? 'all'] as const
}

export function listInvites(eventId: string | undefined): Promise<InviteList> {
  const query = eventId ? `?event_id=${encodeURIComponent(eventId)}` : ''
  return getJson<InviteList>(`/api/invites${query}`)
}

export interface MakeInput {
  role: 'participant' | 'event-manager'
  event_id: string | null
  email: string | null
  days: number
  count: number
}

const quiet = { updateSession: false } as const

export async function makeInvites(client: QueryClient, input: MakeInput): Promise<MadeLink[]> {
  const made = await sendJson<Schemas['MadeInviteLinksOut']>(
    client,
    'POST',
    '/api/invites',
    input,
    quiet,
  )
  return made.links
}

/** `eventId`: an event manager's event; the person must take part in it (admins leave it out). */
export function makeResetLink(
  client: QueryClient,
  email: string,
  eventId?: string,
): Promise<MadeLink> {
  return sendJson<MadeLink>(
    client,
    'POST',
    '/api/invites/reset',
    eventId ? { email, event_id: eventId } : { email },
    quiet,
  )
}

export function revokeInvite(client: QueryClient, id: string): Promise<InviteLink> {
  return sendJson<InviteLink>(client, 'POST', `/api/invites/${id}/revoke`, undefined, quiet)
}

export const DAY_CHOICES = [1, 3, 7, 14, 30] as const

/** Plain words for a failure; field problems come back in `ApiError.fields`. */
export function inviteProblem(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 403) return error.message
    if ([404, 409, 422].includes(error.status)) return error.message
    return "That didn't work, and it's on our side. Try again in a minute."
  }
  return "We couldn't reach PathCreators. Check your internet connection, then try again."
}
