import { useQuery, type QueryClient } from '@tanstack/react-query'

import type { Schemas } from '../../api/client'
import { ApiError, sendJson } from '../../app/auth/session'

/**
 * People and roles (#48): FaithTech admins give and take away the event-manager and admin
 * roles (`/api/admin/people`, admins only). The API keeps the rules of the role commands: an
 * account set up through an invite link whose address nobody has proved is refused
 * (`account_unproven`) unless the admin removes its password first (`reclaim`). Every change
 * is in the audit log.
 */
export type Person = Schemas['AdminPersonOut']
export type PersonGrant = Schemas['AdminPersonGrantOut']
export type People = Schemas['AdminPeopleOut']
export type GrantIn = Schemas['RoleGrantIn']
export type GrantResult = Schemas['RoleGrantOut']
export type GrantableRole = PersonGrant['role']

export const PEOPLE_URL = '/api/admin/people'
export const PEOPLE_QUERY_KEY = ['admin', 'people'] as const

export const ROLE_LABELS: Record<GrantableRole, string> = {
  admin: 'FaithTech admin',
  'event-manager': 'Event manager',
}

/** "Event manager · every event", "Event manager · Build Night", "FaithTech admin". */
export function grantLabel(grant: PersonGrant): string {
  if (grant.role === 'admin') return ROLE_LABELS.admin
  return `${ROLE_LABELS['event-manager']} · ${grant.event_id ? (grant.event_name ?? 'one event') : 'every event'}`
}

async function getJson<T>(url: string): Promise<T> {
  const response = await fetch(url, {
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) {
    let code = `http_${String(response.status)}`
    let message = ''
    try {
      const body = (await response.json()) as { detail?: { code?: string; message?: string } }
      code = body.detail?.code ?? code
      message = body.detail?.message ?? ''
    } catch {
      // Not JSON: keep the status.
    }
    throw new ApiError(response.status, code, message)
  }
  return (await response.json()) as T
}

export function usePeople(search: string) {
  const text = search.trim()
  return useQuery({
    queryKey: [...PEOPLE_QUERY_KEY, text],
    queryFn: () =>
      getJson<People>(text ? `${PEOPLE_URL}?search=${encodeURIComponent(text)}` : PEOPLE_URL),
    placeholderData: (previous) => previous,
  })
}

const quiet = { updateSession: false } as const

export async function grantRole(client: QueryClient, body: GrantIn) {
  const result = await sendJson<GrantResult>(client, 'POST', `${PEOPLE_URL}/grants`, body, quiet)
  await client.invalidateQueries({ queryKey: PEOPLE_QUERY_KEY })
  return result
}

export async function revokeRole(client: QueryClient, person: Person, grant: PersonGrant) {
  const result = await sendJson<Person>(
    client,
    'POST',
    `${PEOPLE_URL}/${encodeURIComponent(person.user_id)}/revoke`,
    { role: grant.role, event_id: grant.event_id },
    quiet,
  )
  await client.invalidateQueries({ queryKey: PEOPLE_QUERY_KEY })
  return result
}

/** The API's messages are written for people; these cover the rest. */
export function messageFor(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === 'forbidden') return 'Only FaithTech admins can change roles.'
    if (error.code === 'not_signed_in') {
      return 'Your session has ended. Sign in again, then try once more.'
    }
    if (error.message) return error.message
    return "This didn't work, and it's on our side. Try again in a minute."
  }
  return "We couldn't reach PathCreators. Check your internet connection, then try again."
}
