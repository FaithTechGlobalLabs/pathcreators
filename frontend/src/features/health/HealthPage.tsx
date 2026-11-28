import { HealthStatus } from './HealthStatus'
import { useHealth } from './useHealth'

export function HealthPage() {
  const { data } = useHealth()
  return (
    <section className="space-y-4">
      <h1 className="text-2xl font-semibold">PathCreators is running</h1>
      <HealthStatus />
      {data && (
        <dl className="grid max-w-md grid-cols-2 gap-x-4 gap-y-1 text-sm text-muted-foreground">
          <dt>Version</dt>
          <dd>{data.version}</dd>
          <dt>Environment</dt>
          <dd>{data.environment}</dd>
          <dt>Schema revision</dt>
          <dd>{data.database.schema_revision ?? 'none'}</dd>
        </dl>
      )}
    </section>
  )
}
