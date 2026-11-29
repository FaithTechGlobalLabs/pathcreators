import { useQuery, type QueryClient } from '@tanstack/react-query'

import type { Schemas } from '../../api/client'
import { ApiError, sendJson } from '../../app/auth/session'

/** The team's GitHub repository as the API returns it (E07.S2, GIT-01 … GIT-05). */
export type TeamRepository = Schemas['TeamRepositoryOut']
export type MemberInvite = Schemas['MemberInviteOut']
export type InviteStatus = MemberInvite['status']

export function repositoryQueryKey(teamId: string) {
  return ['team-repository', teamId] as const
}

function repositoryUrl(teamId: string, rest = ''): string {
  return `/api/team-repository/teams/${encodeURIComponent(teamId)}${rest}`
}

const quiet = { updateSession: false } as const

async function getRepository(teamId: string): Promise<TeamRepository> {
  const response = await fetch(repositoryUrl(teamId), {
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) {
    let code = `http_${String(response.status)}`
    let message = `Request failed with status ${String(response.status)}`
    try {
      const body = (await response.json()) as { detail?: { code?: string; message?: string } }
      code = body.detail?.code ?? code
      message = body.detail?.message ?? message
    } catch {
      // Not JSON: keep the status.
    }
    throw new ApiError(response.status, code, message)
  }
  return (await response.json()) as TeamRepository
}

/** Polls while GitHub is working on it, and slowly while invitations are open. */
export function refetchEvery(data: TeamRepository | undefined): number | false {
  if (!data) return false
  if (data.stage === 'creating') return 3_000
  if (data.stage === 'waiting_for_environment') return 15_000
  const open = data.members.some((m) => ['pending', 'not_invited', 'removing'].includes(m.status))
  return open ? 30_000 : false
}

export function useTeamRepository(teamId: string, enabled = true) {
  return useQuery({
    queryKey: repositoryQueryKey(teamId),
    queryFn: () => getRepository(teamId),
    enabled: enabled && teamId !== '',
    refetchInterval: (query) => refetchEvery(query.state.data),
    retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 1,
  })
}

export function createRepository(client: QueryClient, teamId: string, name: string) {
  return sendJson<TeamRepository>(client, 'POST', repositoryUrl(teamId), { name }, quiet)
}

export function resendInvite(client: QueryClient, teamId: string, userId: string) {
  return sendJson<TeamRepository>(
    client,
    'POST',
    repositoryUrl(teamId, `/members/${encodeURIComponent(userId)}/resend`),
    undefined,
    quiet,
  )
}

/** The API's own words for these are already plain and say what to do. */
const API_WORDS = new Set([
  'invalid_name',
  'name_taken',
  'leader_only',
  'not_ready',
  'team_not_approved',
  'already_requested',
  'busy',
  'resend_limit',
  'already_accepted',
  'no_verified_username',
  'account_gone',
  'github_limit',
  'github_unavailable',
  'github_refused',
  'requests_off',
])

export function repoErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (API_WORDS.has(error.code)) return error.message
    return 'Something went wrong on our side. Try again in a minute; if it keeps happening, use Get help.'
  }
  return "We couldn't reach PathCreators. Check your internet connection, then try again."
}
