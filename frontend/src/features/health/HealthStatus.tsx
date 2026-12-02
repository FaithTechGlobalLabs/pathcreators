import { LiveStatus, type Status } from '../../components/ui/status-dot'
import type { DatabaseState } from './api'
import { useHealth } from './useHealth'

const dbLabel: Record<DatabaseState, string> = {
  connected: 'connected',
  unavailable: 'unavailable',
  not_configured: 'not configured',
}

/** One pill: "API: healthy · DB: connected". The DB part is read by the API from Postgres. */
export function HealthStatus() {
  const { data, isPending, isError } = useHealth()

  let text: string
  let status: Status
  if (isPending) {
    text = 'Checking the API…'
    status = 'pending'
  } else if (isError) {
    text = 'API: unreachable · DB: unknown'
    status = 'failed'
  } else {
    status = data.status === 'healthy' ? 'success' : 'warning'
    text = `API: ${data.status} · DB: ${dbLabel[data.database.status]}`
  }

  return (
    <span role="status" aria-live="polite" data-testid="health-status">
      <LiveStatus status={status}>{text}</LiveStatus>
    </span>
  )
}
