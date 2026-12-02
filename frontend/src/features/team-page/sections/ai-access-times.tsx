import { ClockIcon } from 'lucide-react'

import { Countdown } from '../../../components/ui/countdown'
import { useTeam } from '../../teams/api'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'
import { SectionSkeleton } from './_skeleton'
import { useTeamWindow } from './_status-api'

export { useTeamWindow, WINDOW_POLL_MS, windowQueryKey, type TeamWindow } from './_status-api'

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
 * event's time zone, with the time left counting down (audit T-03). Read-only. Shows a close
 * early or an extension within a minute, which is what the close reminders promise.
 */
function AIAccessTimes({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  const times = useTeamWindow(teamId, team !== undefined)
  if (!team || times.isError) return null
  if (times.isPending) return <SectionSkeleton label="Loading when AI access opens and closes…" />
  const w = times.data
  const zone = zoneLabel(w.timezone)
  const opens = inZone(w.opens_at, zone)
  const closes = inZone(w.closes_at, zone)
  return (
    <div className="grid gap-3">
      <div className="flex items-start gap-4 rounded-lg border bg-card p-5">
        <span
          aria-hidden="true"
          className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-muted [&_svg]:size-5"
        >
          <ClockIcon />
        </span>
        <div className="grid min-w-0 gap-1">
          {w.state === 'upcoming' && (
            <>
              <p className="type-h3 text-foreground">
                AI access opens on {opens} and closes on {closes}.
              </p>
              <p className="text-sm text-muted-foreground">
                Opens in <Countdown to={w.opens_at} suffix="" endedText="a moment" />
              </p>
            </>
          )}
          {w.state === 'open' && (
            <>
              <p className="type-h3 text-foreground">AI access is open until {closes}.</p>
              <p className="text-sm text-muted-foreground">
                <Countdown
                  to={w.closes_at}
                  suffix="left"
                  endedText="Closing now"
                  warnBelowMinutes={30}
                  className="font-medium text-foreground"
                />
              </p>
            </>
          )}
          {w.state === 'closed' && (
            <>
              <p className="type-h3 text-foreground">
                AI access {w.closed_early ? 'was closed early' : 'closed'} on {closes}.
              </p>
              <p className="text-sm text-muted-foreground">
                Your code is safe in your repository and on your laptop.
              </p>
            </>
          )}
        </div>
      </div>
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
  tab: 'build',
  column: 'side',
  Component: AIAccessTimes,
  visible: (team) => team.status === 'approved' && team.my_role !== 'viewer',
}
