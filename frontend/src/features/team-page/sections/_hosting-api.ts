import { useQuery, type QueryClient } from '@tanstack/react-query'

import type { Schemas } from '../../../api/client'
import { ApiError, sendJson } from '../../../app/auth/session'

/** What becomes of the team's repository, app and database after the event (E13.S2, D-10). */
export type TeamClose = Schemas['TeamCloseOut']
export type DownloadLink = Schemas['DownloadLinkOut']

/** While something is under way (a move, a copy), look again often; otherwise once a minute. */
export const CLOSE_POLL_BUSY_MS = 5_000
export const CLOSE_POLL_MS = 60_000

export function closeQueryKey(teamId: string) {
  return ['team-close', teamId] as const
}

function path(teamId: string, rest = ''): string {
  return `/api/team-close/teams/${encodeURIComponent(teamId)}${rest}`
}

async function getClose(teamId: string): Promise<TeamClose> {
  const response = await fetch(path(teamId), {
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
  return (await response.json()) as TeamClose
}

export function busy(close: TeamClose | undefined): boolean {
  return close?.repository.state === 'transfer_requested' || close?.database.state === 'copying'
}

export function useTeamClose(teamId: string, enabled: boolean) {
  return useQuery({
    queryKey: closeQueryKey(teamId),
    queryFn: () => getClose(teamId),
    enabled: enabled && teamId !== '',
    refetchInterval: (query) => (busy(query.state.data) ? CLOSE_POLL_BUSY_MS : CLOSE_POLL_MS),
    retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 1,
  })
}

/** Cancel a requested move during its notice period (any member, or the event's managers). */
export async function cancelTransfer(client: QueryClient, teamId: string): Promise<TeamClose> {
  const close = await sendJson<TeamClose>(
    client,
    'POST',
    path(teamId, '/transfer/cancel'),
    undefined,
    { updateSession: false },
  )
  client.setQueryData(closeQueryKey(teamId), close)
  return close
}

/** The leader's "Move it to my GitHub account": every member is told, then after the notice
 * period the worker moves it. */
export async function requestTransfer(client: QueryClient, teamId: string): Promise<TeamClose> {
  const close = await sendJson<TeamClose>(client, 'POST', path(teamId, '/transfer'), undefined, {
    updateSession: false,
  })
  client.setQueryData(closeQueryKey(teamId), close)
  return close
}

/** A download link for this member only, valid for a few minutes. */
export async function databaseLink(client: QueryClient, teamId: string): Promise<DownloadLink> {
  return sendJson<DownloadLink>(client, 'POST', path(teamId, '/database-download'), undefined, {
    updateSession: false,
  })
}

/** Only ever follow the API's own download path. */
export function safeDownloadUrl(url: string): string | null {
  return /^\/api\/team-close\/downloads\/[A-Za-z0-9_-]{20,100}$/.test(url) ? url : null
}

/** Only ever link to GitHub (or the local fake GitHub) over http(s). */
export function repoHref(value: string | null | undefined): string | null {
  if (!value) return null
  try {
    const url = new URL(value)
    return url.protocol === 'https:' || url.protocol === 'http:' ? url.href : null
  } catch {
    return null
  }
}

/** "1 December 2026 at 18:00": a moment, in the reader's own time. */
export function moment(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  const date = d.toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' })
  const time = d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
  return `${date} at ${time}`
}

/** "14 December 2026": the day, which is what the periods are counted in. */
export function day(iso: string | null | undefined): string {
  if (!iso) return ''
  return new Date(iso).toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  })
}

export function size(bytes: number | null | undefined): string {
  if (bytes == null) return ''
  if (bytes < 1024) return `${String(bytes)} bytes`
  if (bytes < 1024 * 1024) return `${String(Math.round(bytes / 1024))} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}
