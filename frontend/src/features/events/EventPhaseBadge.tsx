import { LiveStatus } from '../../components/ui/status-dot'
import { EVENT_PHASE_DOT } from '../../lib/status-labels'
import { PHASE_LABELS, type EventPhase } from './phase'

/** "● Live", "● Upcoming", "● Ended": the dot pulses only while the event is on. */
export function EventPhaseBadge({ phase, className }: { phase: EventPhase; className?: string }) {
  return (
    <LiveStatus
      status={EVENT_PHASE_DOT[phase === 'past' ? 'ended' : phase]}
      pulse={phase === 'live'}
      className={className}
    >
      {PHASE_LABELS[phase]}
    </LiveStatus>
  )
}
