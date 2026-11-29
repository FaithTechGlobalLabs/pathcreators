import { useQuery, type QueryClient } from '@tanstack/react-query'

import type { Schemas } from '../../../api/client'
import { ApiError, fieldMessages, sendJson } from '../../../app/auth/session'
import type { BadgeVariantProps } from '../../../components/ui/badge-variants'

/** Each team's hosting space and database for one event (PROV-01 … PROV-03, DATA-03). */
export type Environments = Schemas['TeamEnvironmentsOut']
export type Environment = Schemas['TeamEnvironmentOut']
export type Part = Schemas['PartOut']
export type DatabaseSize = Schemas['DatabaseSizeOut']
export type MaintenanceAction = Schemas['MaintenanceIn']['action']

/** How often the panel refreshes while something is being set up. */
export const POLL_MS = 5_000

export function environmentsQueryKey(eventId: string) {
  return ['team-environments', 'event', eventId] as const
}

const quiet = { updateSession: false } as const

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

/** True while something is moving, so the panel should keep refreshing. */
export function needsPolling(data: Environments | undefined): boolean {
  if (!data) return false
  return data.environments.some(
    (env) =>
      env.state === 'provisioning' ||
      env.state === 'removing' ||
      env.database_size.maintenance_pending !== null ||
      env.parts.some(
        (p) => p.state === 'pending' || p.state === 'in_progress' || p.state === 'retrying',
      ),
  )
}

/** Every team's environment for one event. Refreshes every 5 s while anything is moving. */
export function useEnvironments(eventId: string) {
  return useQuery({
    queryKey: environmentsQueryKey(eventId),
    queryFn: () =>
      getJson<Environments>(`/api/team-environments/events/${encodeURIComponent(eventId)}`),
    enabled: eventId !== '',
    retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 1,
    refetchInterval: (query) => (needsPolling(query.state.data) ? POLL_MS : false),
  })
}

function teamUrl(teamId: string, rest: string): string {
  return `/api/team-environments/teams/${encodeURIComponent(teamId)}${rest}`
}

export function startProvisioning(client: QueryClient, teamId: string) {
  return sendJson<Environment>(client, 'POST', teamUrl(teamId, '/provision'), undefined, quiet)
}

/** Queue every failed (or still retrying) part again. */
export function retryFailed(client: QueryClient, teamId: string) {
  return sendJson<Environment>(client, 'POST', teamUrl(teamId, '/retry'), undefined, quiet)
}

/** Run one part again from the start, even if it worked. */
export function reprovisionPart(client: QueryClient, teamId: string, part: string) {
  return sendJson<Environment>(
    client,
    'POST',
    teamUrl(teamId, `/parts/${encodeURIComponent(part)}/reprovision`),
    undefined,
    quiet,
  )
}

export function databaseMaintenance(
  client: QueryClient,
  teamId: string,
  action: MaintenanceAction,
) {
  return sendJson<Environment>(
    client,
    'POST',
    teamUrl(teamId, '/database/maintenance'),
    { action },
    quiet,
  )
}

export const CATCH_ALL = "This didn't work, and it's on our side. Try again in a minute."

/**
 * Plain words for whatever went wrong. This API's messages already say what happened and
 * what to do, so they are shown as they are; bare HTTP failures get the catch-all.
 */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === 'forbidden' || error.status === 403) {
      return "Your account can't manage this event. Ask a FaithTech admin if you think it should."
    }
    if (error.code === 'not_signed_in') {
      return 'Your session has ended. Sign in again, then try once more.'
    }
    if (error.code === 'csrf_failed') return 'This page is out of date. Reload it, then try again.'
    if (error.code.startsWith('http_')) return CATCH_ALL
    return error.message
  }
  return "We couldn't reach PathCreators. Check your internet connection, then try again."
}

type BadgeVariant = NonNullable<BadgeVariantProps['variant']>

export function envBadgeVariant(state: Environment['state']): BadgeVariant {
  switch (state) {
    case 'awaiting_repo':
    case 'ready':
    case 'active':
      return 'success'
    case 'approved':
    case 'provisioning':
    case 'creating_repo':
      return 'info'
    case 'failed':
      return 'destructive'
    case 'closed':
    case 'archived':
    case 'removing':
      return 'secondary'
  }
}

const MAINTENANCE_LABELS: Record<MaintenanceAction, string> = {
  cleanup: 'Opening a cleanup window',
  compact: 'Compacting',
  end: 'Ending the cleanup window',
  check: 'Checking the size',
}

/** What the worker is about to do to this team's database, in words, if anything. */
export function pendingMaintenance(size: DatabaseSize): string | null {
  const action = size.maintenance_pending as MaintenanceAction | null
  return action ? `${MAINTENANCE_LABELS[action]}… this takes a moment.` : null
}

export const PART_STATE: Record<Part['state'], { label: string; variant: BadgeVariant }> = {
  pending: { label: 'Waiting', variant: 'secondary' },
  in_progress: { label: 'Setting up', variant: 'info' },
  retrying: { label: 'Trying again', variant: 'warning' },
  succeeded: { label: 'Done', variant: 'success' },
  failed: { label: 'Failed', variant: 'destructive' },
}

/** True when a part needs a person: it failed, or keeps failing and is being retried. */
export function isStuck(part: Part): boolean {
  return part.state === 'failed' || part.state === 'retrying'
}

/** `14:05` in the event's time zone, with the day in front when it isn't today. */
export function formatTime(iso: string, timeZone: string, now = new Date()): string {
  const date = new Date(iso)
  const day = (d: Date) =>
    new Intl.DateTimeFormat('en-CA', { timeZone, dateStyle: 'short' }).format(d)
  const time = new Intl.DateTimeFormat('en-GB', {
    timeZone,
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
  if (day(date) === day(now)) return time
  const date_ = new Intl.DateTimeFormat('en-GB', {
    timeZone,
    weekday: 'short',
    day: 'numeric',
    month: 'short',
  }).format(date)
  return `${date_}, ${time}`
}

/** Share of the limit in use (0.84 = 84 %), or null when the size hasn't been checked yet. */
export function sizeRatio(size: DatabaseSize): number | null {
  return size.bytes === null ? null : size.bytes / (size.limit_mb * 1024 * 1024)
}

/** `412 MB of 500 MB (82%)`, or just the limit when the size hasn't been checked yet. */
export function formatSize(size: DatabaseSize): string {
  const ratio = sizeRatio(size)
  if (size.bytes === null || ratio === null) {
    return `Limit ${String(size.limit_mb)} MB (not checked yet)`
  }
  const mb = size.bytes / (1024 * 1024)
  const shown = mb < 10 ? mb.toFixed(1) : Math.round(mb).toString()
  return `${shown} MB of ${String(size.limit_mb)} MB (${String(Math.floor(ratio * 100))}%)`
}

/** Where a team's database stands against its limit (DATA-03): in a cleanup window (writes
 * allowed whatever its size), at the limit (100 % or more, or locked by the size job), near it
 * (80 % or more), or none of these. */
export type SizeLevel = 'cleanup' | 'at_limit' | 'near_limit'

export const NEAR_LIMIT = 0.8

export function sizeLevel(size: DatabaseSize): SizeLevel | null {
  if (size.state === 'cleanup') return 'cleanup'
  if (size.state === 'read_only' || size.state === 'stopped') return 'at_limit'
  const ratio = sizeRatio(size)
  if (ratio !== null && ratio >= 1) return 'at_limit'
  if (size.state === 'near_limit' || (ratio !== null && ratio >= NEAR_LIMIT)) return 'near_limit'
  return null
}

/** The teams of an event at and near their database limit, by name, for the panel's summary. */
export function sizeSummary(environments: Environment[]): Record<SizeLevel, string[]> {
  const summary: Record<SizeLevel, string[]> = { cleanup: [], at_limit: [], near_limit: [] }
  for (const env of environments) {
    const level = sizeLevel(env.database_size)
    if (level) summary[level].push(env.team_name)
  }
  return summary
}

/** What a flagged database size means, in plain words; null when there is nothing to flag. */
export function sizeFlag(size: DatabaseSize, timeZone: string): string | null {
  switch (size.state) {
    case 'near_limit':
      return 'Near its size limit'
    case 'read_only':
      return 'Read-only: over its size limit'
    case 'stopped':
      return 'Stopped: far over its size limit'
    case 'cleanup':
      return size.cleanup_until
        ? `Cleanup window open until ${formatTime(size.cleanup_until, timeZone)}, writes allowed`
        : 'Cleanup window open, writes allowed'
    case 'ok':
    case 'unknown':
      return null
  }
}
