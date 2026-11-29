import { useQuery, type QueryClient } from '@tanstack/react-query'

import type { Schemas } from '../../../api/client'
import { ApiError, sendJson } from '../../../app/auth/session'

/** Whether the team can search Mobbin from the team page now (E10.S3, DES-06). */
export type InspirationStatus = Schemas['InspirationStatusOut']
export type InspirationResults = Schemas['InspirationResultsOut']
export type InspirationResult = Schemas['InspirationResultOut']
export type InspirationSearch = Schemas['InspirationSearchIn']

export function inspirationQueryKey(teamId: string) {
  return ['inspiration', teamId] as const
}

async function getStatus(teamId: string): Promise<InspirationStatus> {
  const response = await fetch(`/api/inspiration/teams/${encodeURIComponent(teamId)}`, {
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
    throw new ApiError(response.status, code, message, {})
  }
  return (await response.json()) as InspirationStatus
}

export function useInspirationStatus(teamId: string, enabled: boolean) {
  return useQuery({
    queryKey: inspirationQueryKey(teamId),
    queryFn: () => getStatus(teamId),
    enabled: enabled && teamId !== '',
    retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 1,
  })
}

/**
 * One search, counted against the team's design quota (shared with Claude Code). The results
 * are held only by the component that asked, never in the query cache or browser storage
 * (Mobbin's terms: no caching or storing of results, DES-07).
 */
export async function searchInspiration(
  client: QueryClient,
  teamId: string,
  search: InspirationSearch,
): Promise<InspirationResults> {
  return sendJson<InspirationResults>(
    client,
    'POST',
    `/api/inspiration/teams/${encodeURIComponent(teamId)}/search`,
    search,
    { updateSession: false },
  )
}

/** Codes that mean the team has no design searches left. */
export const QUOTA_CODES = new Set(['design_quota', 'design_quota_none'])
/** Codes that mean PathCreators has no Mobbin account connected. */
export const NOT_SET_UP_CODES = new Set(['upstream_not_configured', 'design_disabled'])

/**
 * The last check before an `<img src>` or a link. The API already keeps only URLs on Mobbin's
 * own hosts (its configured `mobbin_image_hosts`); this refuses anything that isn't a plain web
 * address on top: https, no credentials. Plain http is let through for loopback only, where the
 * local fake Mobbin runs (the API allows http only when the configured Mobbin itself is http).
 */
export function mobbinUrl(value: string | null | undefined): string | null {
  if (!value) return null
  try {
    const url = new URL(value)
    if (url.username || url.password) return null
    if (url.protocol === 'https:') return url.href
    const loopback = url.hostname === '127.0.0.1' || url.hostname === 'localhost'
    return url.protocol === 'http:' && loopback ? url.href : null
  } catch {
    return null
  }
}
