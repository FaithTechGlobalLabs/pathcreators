import { useMyHelpRequests, type MyHelpRequest } from './api'

/**
 * The team's help requests, for the team page's Get help drawer and its "1 open" count (audit
 * T-06: the leader should see the team's requests, not only their own).
 *
 * TODO(api): the team-level list and count come with the ux/backend-apis branch
 * (`GET /api/help/teams/{team_id}` for every member's requests). Until it merges this reads
 * `/mine`, so each person sees the requests they sent. Swap the query here; the drawer, the
 * count and the Help tab read only this hook.
 */
export function useTeamHelpRequests(teamId: string, enabled: boolean) {
  return useMyHelpRequests(teamId, enabled)
}

/** Requests nobody has resolved yet: open, or being looked at. */
export function openRequests(requests: readonly MyHelpRequest[] | undefined): MyHelpRequest[] {
  return (requests ?? []).filter((r) => r.status !== 'resolved')
}

/** Open first (newest first), then resolved (newest first). */
export function sortRequests(requests: readonly MyHelpRequest[]): MyHelpRequest[] {
  const rank = (r: MyHelpRequest) => (r.status === 'resolved' ? 1 : 0)
  return [...requests].sort((a, b) => rank(a) - rank(b) || b.created_at.localeCompare(a.created_at))
}
