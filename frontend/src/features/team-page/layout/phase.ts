import type { Status } from '../../../components/ui/status-dot'
import type { Team } from '../../teams/api'
import type { TeamWindow } from '../sections/_status-api'

/**
 * Where the event is now, for the header (audit T-07: never "starts 10:21" while it's live).
 * AI access times are the truth when the team has them (approved teams); otherwise the event's
 * own start and end.
 */
export type Phase =
  | { kind: 'before'; status: Status; label: string; at: string }
  | { kind: 'live'; status: Status; label: string; closesAt: string | null }
  | { kind: 'ended'; status: Status; label: string }

export function phaseOf(team: Team, window: TeamWindow | undefined, now = new Date()): Phase {
  if (window) {
    if (window.state === 'open') {
      return { kind: 'live', status: 'success', label: 'Live now', closesAt: window.closes_at }
    }
    if (window.state === 'closed') {
      return {
        kind: 'ended',
        status: 'idle',
        label: window.closed_early ? 'AI access closed early' : 'Ended',
      }
    }
    return { kind: 'before', status: 'pending', label: 'AI opens', at: window.opens_at }
  }
  const starts = new Date(team.event.starts_at)
  const ends = new Date(team.event.ends_at)
  if (now < starts) {
    return { kind: 'before', status: 'pending', label: 'Starts', at: team.event.starts_at }
  }
  if (now < ends) return { kind: 'live', status: 'success', label: 'Live now', closesAt: null }
  return { kind: 'ended', status: 'idle', label: 'Ended' }
}
