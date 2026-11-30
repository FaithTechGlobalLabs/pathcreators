import { ArrowRightIcon } from 'lucide-react'
import { Link } from 'react-router'

import { cn } from '../../components/cn'
import { focusRing } from '../../components/ui/styles'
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
      <BuildStoryLink />
    </section>
  )
}

/** The way to the public "How this was built" page, for everyone, signed in or not. */
function BuildStoryLink() {
  return (
    <div className="mt-10 max-w-md space-y-1 border-t pt-6">
      <Link
        to="/how-this-was-built"
        className={cn(
          'inline-flex items-center gap-2 rounded-sm font-display text-lg text-link underline underline-offset-4',
          focusRing,
        )}
      >
        How PathCreators was built
        <ArrowRightIcon className="size-4" aria-hidden="true" />
      </Link>
      <p className="text-sm text-muted-foreground">
        The plan against the clock, the code and its tests, and the people behind it.
      </p>
    </div>
  )
}
