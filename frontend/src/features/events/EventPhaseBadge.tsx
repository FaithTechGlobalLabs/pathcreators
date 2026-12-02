import { LiveStatus, type Status } from '../../components/ui/status-dot'
import { PHASE_LABELS, type EventPhase } from './phase'

const STATUS: Record<EventPhase, Status> = {
  live: 'success',
  upcoming: 'running',
  past: 'idle',
}

/** "● Live", "● Upcoming", "● Past": the dot pulses only while the event is on. */
export function EventPhaseBadge({ phase, className }: { phase: EventPhase; className?: string }) {
  return (
    <LiveStatus status={STATUS[phase]} pulse={phase === 'live'} className={className}>
      {PHASE_LABELS[phase]}
    </LiveStatus>
  )
}
