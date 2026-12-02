import { Breadcrumbs } from '../../components/ui/breadcrumbs'
import { Card } from '../../components/ui/card'
import { PageHeader } from '../../components/ui/page-header'
import { SkeletonText } from '../../components/ui/skeleton'
import { HealthStatus } from './HealthStatus'
import { useHealth } from './useHealth'

/** /status (admins): is the API up and can it reach its database; which version runs. */
export function HealthPage() {
  const { data, isPending } = useHealth()
  return (
    <>
      <PageHeader
        breadcrumbs={
          <Breadcrumbs items={[{ label: 'Home', to: '/' }, { label: 'System status' }]} />
        }
        title="System status"
        description="Whether the API is up and can reach its database. Checked every 15 seconds."
        meta={<HealthStatus />}
      />
      <Card className="max-w-content p-6">
        {isPending ? (
          <SkeletonText lines={3} className="max-w-sm" />
        ) : data ? (
          <dl className="grid gap-x-8 gap-y-3 text-sm sm:grid-cols-[12rem_1fr]">
            <dt className="text-muted-foreground">Version</dt>
            <dd className="font-mono">{data.version}</dd>
            <dt className="text-muted-foreground">Environment</dt>
            <dd className="font-mono">{data.environment}</dd>
            <dt className="text-muted-foreground">Database schema revision</dt>
            <dd className="font-mono">{data.database.schema_revision ?? 'none'}</dd>
          </dl>
        ) : (
          <p className="text-sm text-muted-foreground">
            The API didn’t answer, so there are no details to show.
          </p>
        )}
      </Card>
    </>
  )
}
