import { useQuery, type QueryClient } from '@tanstack/react-query'

import type { Schemas } from '../../api/client'
import { ApiError, fieldMessages, sendJson } from '../../app/auth/session'

/** A team as the API returns it: members, roles and what the person asking may do. */
export type Team = Schemas['TeamOut']
export type Member = Schemas['MemberOut']
export type TeamSummary = Schemas['TeamSummaryOut']
export type OpenEvent = Schemas['OpenEventOut']
export type Invites = Schemas['InvitesOut']
export type Invite = Schemas['InviteOut']
export type JoinLink = Schemas['JoinLinkOut']
export type InvitePreview = Schemas['InvitePreviewOut']
export type Accepted = Schemas['AcceptOut']
export type MemberRemoved = Schemas['MemberRemovedOut']

/**
 * A join link the leader has just been handed (its `url` is only ever shown then), and why:
 * `made` by the leader, or `member_removed` when removing someone replaced the old one.
 */
export interface FreshJoinLink {
  link: JoinLink
  reason: 'made' | 'member_removed'
}

export const MY_TEAMS_QUERY_KEY = ['teams', 'mine'] as const
export const OPEN_EVENTS_QUERY_KEY = ['teams', 'open-events'] as const

export function teamQueryKey(id: string) {
  return ['teams', 'team', id] as const
}

export function freshJoinLinkQueryKey(id: string) {
  return ['teams', 'team', id, 'fresh-join-link'] as const
}

/** The fresh join link for this team in this tab, if any (never fetched, only set). */
export function useFreshJoinLink(teamId: string) {
  return useQuery<FreshJoinLink | null>({
    queryKey: freshJoinLinkQueryKey(teamId),
    queryFn: () => null,
    staleTime: Infinity,
    gcTime: Infinity,
  })
}

export function invitesQueryKey(id: string) {
  return ['teams', 'team', id, 'invites'] as const
}

const quiet = { updateSession: false } as const

function teamUrl(id: string, rest = ''): string {
  return `/api/teams/${encodeURIComponent(id)}${rest}`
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

/** The teams you're on. */
export function useMyTeams() {
  return useQuery({
    queryKey: MY_TEAMS_QUERY_KEY,
    queryFn: () => getJson<TeamSummary[]>('/api/teams/mine'),
  })
}

/** Events you can still register a team for. */
export function useOpenEvents() {
  return useQuery({
    queryKey: OPEN_EVENTS_QUERY_KEY,
    queryFn: () => getJson<OpenEvent[]>('/api/teams/open-events'),
  })
}

/** One team. Every team-page section reads it from the same cache entry. */
export function useTeam(id: string) {
  return useQuery({
    queryKey: teamQueryKey(id),
    queryFn: () => getJson<Team>(teamUrl(id)),
    enabled: id !== '',
    retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 1,
  })
}

/** Open email invites and the join link (leader only). */
export function useInvites(id: string, enabled: boolean) {
  return useQuery({
    queryKey: invitesQueryKey(id),
    queryFn: () => getJson<Invites>(teamUrl(id, '/invites')),
    enabled,
  })
}

export function registerTeam(
  client: QueryClient,
  body: { event_id: string; name: string; is_builder: boolean },
) {
  return sendJson<Team>(client, 'POST', '/api/teams', body, quiet)
}

export function previewInvite(client: QueryClient, token: string) {
  return sendJson<InvitePreview>(client, 'POST', '/api/teams/invites/preview', { token }, quiet)
}

export function acceptInvite(client: QueryClient, token: string) {
  return sendJson<Accepted>(client, 'POST', '/api/teams/invites/accept', { token }, quiet)
}

export function sendInvite(client: QueryClient, teamId: string, email: string) {
  return sendJson<Invite>(client, 'POST', teamUrl(teamId, '/invites'), { email }, quiet)
}

export function cancelInvite(client: QueryClient, teamId: string, inviteId: string) {
  return sendJson<Invites>(
    client,
    'DELETE',
    teamUrl(teamId, `/invites/${encodeURIComponent(inviteId)}`),
    undefined,
    quiet,
  )
}

export function makeJoinLink(client: QueryClient, teamId: string) {
  return sendJson<JoinLink>(client, 'POST', teamUrl(teamId, '/join-link'), undefined, quiet)
}

export function turnOffJoinLink(client: QueryClient, teamId: string) {
  return sendJson<Invites>(client, 'DELETE', teamUrl(teamId, '/join-link'), undefined, quiet)
}

export function setBuilder(
  client: QueryClient,
  teamId: string,
  userId: string,
  isBuilder: boolean,
) {
  return sendJson<Team>(
    client,
    'PATCH',
    teamUrl(teamId, `/members/${encodeURIComponent(userId)}`),
    { is_builder: isBuilder },
    quiet,
  )
}

export function removeMember(client: QueryClient, teamId: string, userId: string) {
  return sendJson<MemberRemoved>(
    client,
    'DELETE',
    teamUrl(teamId, `/members/${encodeURIComponent(userId)}`),
    undefined,
    quiet,
  )
}

export function makeLeader(client: QueryClient, teamId: string, userId: string) {
  return sendJson<Team>(client, 'POST', teamUrl(teamId, '/leader'), { user_id: userId }, quiet)
}

export function withdrawTeam(client: QueryClient, teamId: string) {
  return sendJson<Team>(client, 'POST', teamUrl(teamId, '/withdraw'), undefined, quiet)
}

/** Codes whose API message already says what happened and what to do (voice guide §4). */
const API_WORDS = new Set([
  'already_on_team',
  'email_unconfirmed',
  'reason_required',
  'reason_too_long',
  'team_full',
  'event_full',
  'registration_closed',
  'invite_invalid',
  'invite_wrong_account',
  'team_withdrawn',
  'team_rejected',
  'leader_cannot_leave',
  'too_many_invites',
  'email_not_sent',
  'invalid_email',
  'invalid_team_name',
  'already_member',
  'already_leader',
  'event_ended',
  'forbidden',
])

const MESSAGES: Record<string, string> = {
  not_found: "We can't find that team. It may have been withdrawn, or you may not be on it.",
  not_signed_in: 'Your session has ended. Sign in again, then try once more.',
  csrf_failed: 'This page is out of date. Reload it, then try again.',
}

export const CATCH_ALL = "This didn't work, and it's on our side. Try again in a minute."

/** Plain words for whatever went wrong. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (API_WORDS.has(error.code)) return error.message
    return MESSAGES[error.code] ?? CATCH_ALL
  }
  return "We couldn't reach PathCreators. Check your internet connection, then try again."
}

/** Router state a page leaves for the team page, so it can say what just happened. */
export interface TeamPageState {
  notice?: 'registered' | 'joined'
}
