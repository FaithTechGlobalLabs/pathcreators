import { useQueryClient } from '@tanstack/react-query'

import { invitesQueryKey, MY_TEAMS_QUERY_KEY, teamQueryKey, type Team } from './api'

/** After a change: store the team the API answered with (or refetch it), and refresh lists. */
export function useTeamUpdate(teamId: string) {
  const client = useQueryClient()
  return {
    client,
    stored: (team: Team) => {
      client.setQueryData(teamQueryKey(teamId), team)
      void client.invalidateQueries({ queryKey: MY_TEAMS_QUERY_KEY })
    },
    refresh: () => {
      void client.invalidateQueries({ queryKey: teamQueryKey(teamId), exact: true })
      void client.invalidateQueries({ queryKey: invitesQueryKey(teamId) })
      void client.invalidateQueries({ queryKey: MY_TEAMS_QUERY_KEY })
    },
  }
}
