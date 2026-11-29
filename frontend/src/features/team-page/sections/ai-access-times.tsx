import { useQuery } from '@tanstack/react-query'

import { api, type Schemas } from '../../../api/client'
import { ApiError } from '../../../app/auth/session'
import { useTeam } from '../../teams/api'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'

/** When the team's AI access opens and closes, as the API tells its members (E13.S1). */
export type TeamWindow = Schemas['TeamWindowOut']

/** Close early and extend show within a minute; the close reminders point here. */
export const WINDOW_POLL_MS = 60_000

export function windowQueryKey(teamId: string) {
  return ['event-close', 'window', teamId] as const
}

async function getWindow(teamId: string): Promise<TeamWindow> {
  const { data, error, response } = await api.GET('/api/event-close/teams/{team_id}/window', {
    params: { path: { team_id: teamId } },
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

export function useTeamWindow(teamId: string, enabled: boolean) {
  return useQuery({
    queryKey: windowQueryKey(teamId),
    queryFn: () => getWindow(teamId),
    enabled: enabled && teamId !== '',
    refetchInterval: WINDOW_POLL_MS,
    retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 1,
  })
}

/** "Saturday 14 March at 10:00 pm", in the event's own time zone (the voice guide's clock). */
export function inZone(iso: string, timeZone: string): string {
  let parts: Intl.DateTimeFormatPart[]
  try {
    parts = new Intl.DateTimeFormat('en-GB', {
      timeZone,
      weekday: 'long',
      day: 'numeric',
      month: 'long',
      hour: 'numeric',
      minute: '2-digit',
      hour12: true,
    }).formatToParts(new Date(iso))
  } catch {
    return inZone(iso, 'UTC')
  }
  const part = (type: Intl.DateTimeFormatPartTypes) =>
    parts.find((p) => p.type === type)?.value ?? ''
  const period = part('dayPeriod').toLowerCase().replace(/\./g, '')
  return `${part('weekday')} ${part('day')} ${part('month')} at ${part('hour')}:${part('minute')} ${period}`
}

function zoneLabel(timeZone: string): string {
  try {
    new Intl.DateTimeFormat('en-GB', { timeZone })
    return timeZone
  } catch {
    return 'UTC'
  }
}

/**
 * "AI access": when Creator (Claude Code through PathCreators) works for the team, in the
 * event's time zone. Read-only. Shows a close early or an extension within a minute, which is
 * what the close reminders promise.
 */
function AIAccessTimes({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  const times = useTeamWindow(teamId, team !== undefined)
  if (!team || times.isError) return null
  if (times.isPending) {
    return (
      <p role="status" className="text-muted-foreground">
        Loading when AI access opens and closes…
      </p>
    )
  }
  const w = times.data
  const zone = zoneLabel(w.timezone)
  const opens = inZone(w.opens_at, zone)
  const closes = inZone(w.closes_at, zone)
  return (
    <div className="space-y-2">
      {w.state === 'upcoming' && (
        <p className="text-lg font-semibold">
          AI access opens on {opens} and closes on {closes}.
        </p>
      )}
      {w.state === 'open' && (
        <p className="text-lg font-semibold">AI access is open until {closes}.</p>
      )}
      {w.state === 'closed' && (
        <>
          <p className="text-lg font-semibold">
            AI access {w.closed_early ? 'was closed early' : 'closed'} on {closes}.
          </p>
          <p>Your code is safe in your repository and on your laptop.</p>
        </>
      )}
      <p className="text-sm text-muted-foreground">
        Times are in {zone} time. If the organisers change them, the new times show here.
      </p>
    </div>
  )
}

export const section: TeamPageSection = {
  id: 'ai-access',
  title: 'AI access',
  linkLabel: 'Go to when AI access opens and closes',
  order: 45,
  group: 'build',
  Component: AIAccessTimes,
  visible: (team) => team.status === 'approved' && team.my_role !== 'viewer',
}
