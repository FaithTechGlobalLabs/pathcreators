import type { DatabaseState } from './api'
import { useHealth } from './useHealth'

const dbLabel: Record<DatabaseState, string> = {
  connected: 'connected',
  unavailable: 'unavailable',
  not_configured: 'not configured',
}

/** One line: "API: healthy · DB: connected". The DB part is read by the API from Postgres. */
export function HealthStatus() {
  const { data, isPending, isError } = useHealth()

  let text: string
  let ok = false
  if (isPending) {
    text = 'Checking the API…'
  } else if (isError) {
    text = 'API: unreachable · DB: unknown'
  } else {
    ok = data.status === 'healthy'
    text = `API: ${data.status} · DB: ${dbLabel[data.database.status]}`
  }

  return (
    <p
      role="status"
      aria-live="polite"
      data-testid="health-status"
      className={`inline-flex items-center gap-2 rounded-md px-3 py-2 font-mono text-sm ${
        ok ? 'bg-emerald-50 text-emerald-900' : 'bg-amber-50 text-amber-900'
      }`}
    >
      <span
        aria-hidden="true"
        className={`size-2 rounded-full ${ok ? 'bg-emerald-600' : 'bg-amber-500'}`}
      />
      {text}
    </p>
  )
}
