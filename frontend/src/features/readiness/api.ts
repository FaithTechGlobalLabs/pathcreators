import { useQuery, useQueryClient, type QueryKey } from '@tanstack/react-query'
import { useEffect } from 'react'

import { api, type Schemas } from '../../api/client'
import { ApiError } from '../../app/auth/session'

/** Your readiness checklist on a team, as the API works it out (E11.S1, TBX-05). */
export type Readiness = Schemas['TeamReadinessOut']
export type ReadinessItem = Schemas['ReadinessItemOut']
export type ItemKey = ReadinessItem['key']
export type ItemStatus = ReadinessItem['status']
export type Reason = ReadinessItem['reason']
export type Environment = Readiness['environment']

/** How often the checklist looks again while the page is open (and in front). */
export const READINESS_POLL_MS = 15_000

export function readinessQueryKey(teamId: string) {
  return ['team-readiness', teamId] as const
}

/**
 * The queries other sections keep for this team. When one of them gets new data (the leader
 * created the repository, a deploy finished, the intake was saved), the checklist looks again
 * at once instead of waiting for its next poll.
 */
export function relatedQueryKeys(teamId: string): QueryKey[] {
  return [
    ['team-repository', teamId],
    ['deployments', teamId],
    ['intake', teamId, 'me'],
    ['teams', 'team', teamId],
  ]
}

function startsWith(key: QueryKey, prefix: QueryKey): boolean {
  return prefix.every((part, i) => key[i] === part)
}

async function getReadiness(teamId: string): Promise<Readiness> {
  const { data, error, response } = await api.GET('/api/team-readiness/teams/{team_id}', {
    params: { path: { team_id: teamId } },
    // An absolute same-origin URL, and the current `fetch` (so tests' stubs are used too).
    baseUrl: window.location.origin,
    fetch: (request: Request) => fetch(request),
  })
  if (data) return data
  const detail = (error as { detail?: { code?: string; message?: string } } | undefined)?.detail
  throw new ApiError(
    response.status,
    detail?.code ?? `http_${String(response.status)}`,
    detail?.message ?? `Request failed with status ${String(response.status)}`,
    {},
  )
}

/**
 * The checklist, kept live: polled every 15 seconds while the tab is in front, fetched again
 * when you come back to the tab (React Query's refetch on focus), and as soon as a related
 * section's data changes.
 */
export function useReadiness(teamId: string, enabled: boolean) {
  const client = useQueryClient()
  useEffect(() => {
    if (!enabled || teamId === '') return
    const related = relatedQueryKeys(teamId)
    const cache = client.getQueryCache()
    const isRelated = (key: QueryKey) => related.some((prefix) => startsWith(key, prefix))
    // What each related query holds now, so the first change after this is noticed.
    const seen = new WeakMap<object, unknown>()
    for (const query of cache.findAll()) {
      if (isRelated(query.queryKey)) seen.set(query, query.state.data)
    }
    return cache.subscribe((event) => {
      if (event.type !== 'updated' || event.action.type !== 'success') return
      const { query } = event
      if (!isRelated(query.queryKey as QueryKey)) return
      // Structural sharing keeps the same object when nothing changed: ignore those polls, and
      // a query's first load (nothing changed for the checklist then).
      const data: unknown = query.state.data
      const before = seen.get(query)
      seen.set(query, data)
      if (before === undefined || before === data) return
      // Several parts of the page keep the checklist (the Overview, the checklist itself, the
      // guide): they all see the change, but one request is enough.
      void client.invalidateQueries(
        { queryKey: readinessQueryKey(teamId) },
        { cancelRefetch: false },
      )
    })
  }, [client, enabled, teamId])

  return useQuery({
    queryKey: readinessQueryKey(teamId),
    queryFn: () => getReadiness(teamId),
    enabled: enabled && teamId !== '',
    refetchInterval: READINESS_POLL_MS,
    retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 1,
  })
}
