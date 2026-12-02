import { useQuery } from '@tanstack/react-query'

import type { Schemas } from '../../api/client'
import { getJson, MINE_POLL_MS, noRetryOn4xx } from './api'

/**
 * The team's help requests, for the team page's Get help drawer, its count and the Help tab
 * (audit T-06: the leader sees the team's requests, not only their own). Backend:
 * `GET /api/help/teams/{team_id}` and `/count`. Someone else's message and the organiser's
 * note to them stay with them: null here, `mine` false.
 */
export type TeamHelpRequests = Schemas['TeamHelpRequestsOut']
export type TeamHelpRequest = Schemas['TeamHelpRequestOut']
export type TeamHelpCount = Schemas['TeamHelpCountOut']

/** How often the "N open" count looks again, so a teammate's new request shows up. */
export const COUNT_POLL_MS = 60_000

export function teamHelpQueryKey(teamId: string) {
  return ['help', 'team', teamId, 'all'] as const
}

export function teamHelpCountQueryKey(teamId: string) {
  return ['help', 'team', teamId, 'count'] as const
}

const team = (teamId: string) => `/api/help/teams/${encodeURIComponent(teamId)}`

/** Every request on the team, resolved ones too. Refreshes while one is still open. */
export function useTeamHelpRequests(teamId: string, enabled: boolean) {
  return useQuery({
    queryKey: teamHelpQueryKey(teamId),
    queryFn: () => getJson<TeamHelpRequests>(`${team(teamId)}?include_resolved=true`),
    enabled: enabled && teamId !== '',
    retry: noRetryOn4xx,
    refetchInterval: (query) =>
      query.state.data?.requests.some((r) => r.status !== 'resolved') ? MINE_POLL_MS : false,
  })
}

/** The team's unresolved requests (open plus in progress), for the Get help button. */
export function useTeamHelpCount(teamId: string, enabled: boolean) {
  return useQuery({
    queryKey: teamHelpCountQueryKey(teamId),
    queryFn: () => getJson<TeamHelpCount>(`${team(teamId)}/count`),
    enabled: enabled && teamId !== '',
    retry: noRetryOn4xx,
    refetchInterval: COUNT_POLL_MS,
  })
}

/** Open first (newest first), then resolved (newest first). */
export function sortRequests<T extends { status: string; created_at: string }>(
  requests: readonly T[],
): T[] {
  const rank = (r: T) => (r.status === 'resolved' ? 1 : 0)
  return [...requests].sort((a, b) => rank(a) - rank(b) || b.created_at.localeCompare(a.created_at))
}
