import type { Status } from '../../../components/ui/status-dot'
import type { Team } from '../../teams/api'
import type { TeamWindow } from '../sections/_status-api'
import {
  aiAccess,
  aiAccessLine,
  EVENT_PHASE,
  EVENT_PHASE_DOT,
  eventPhase,
  type EventPhaseKey,
} from '../../../lib/status-labels'

/**
 * Where the event is now, for the header: its phase by the one shared rule (Upcoming, Live,
 * Ended: lib/status-labels `eventPhase`) and, as a separate line, where AI access is ("AI open
 * until 18:30", "AI closed"). The team's own AI access times (approved teams) are the freshest;
 * otherwise the event's. Closing AI access early never makes a running event read "Ended".
 */
export interface Phase {
  kind: EventPhaseKey
  status: Status
  label: string
  /** When the event starts, while it's upcoming. */
  startsAt: string | null
  /** The AI access line, or null when its times aren't known. */
  ai: string | null
  /** When AI access closes, while it's open (for the countdown). */
  aiClosesAt: string | null
}

export function phaseOf(team: Team, window: TeamWindow | undefined, now = new Date()): Phase {
  const times = {
    ...team.event,
    window_opens_at: window?.opens_at ?? team.event.window_opens_at,
    window_closes_at: window?.closes_at ?? team.event.window_closes_at,
    closed_early: window?.closed_early ?? false,
  }
  const kind = eventPhase(times, now)
  const open = aiAccess(times, now) === 'open'
  return {
    kind,
    status: EVENT_PHASE_DOT[kind],
    label: EVENT_PHASE[kind],
    startsAt: kind === 'upcoming' ? team.event.starts_at : null,
    ai: aiAccessLine(times, now),
    aiClosesAt: open ? times.window_closes_at : null,
  }
}

/** Whether the team's event is over (its end time has passed): the page shows what happens
 * after it, never what to do during it (#28). */
export function eventHasEnded(team: Team, now = new Date()): boolean {
  return now.getTime() >= new Date(team.event.ends_at).getTime()
}
