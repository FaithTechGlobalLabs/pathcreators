import { Button } from '../../../components/ui/button'
import { EventSpendBreakdown } from '../../events/SpendBreakdown'
import { useConsoleEvent } from '../layout/console-event'
import type { ConsolePanel } from '../registry'

/**
 * Console panel: what the chosen event's teams cost (E13.S3, COST-03): AI so far, and hosting,
 * database and builds estimated for the AI access window, per team and for the whole event. The
 * view lives with the events feature (`events/SpendBreakdown.tsx`).
 */
export function SpendPanel() {
  const { status, event, retry } = useConsoleEvent()
  if (status === 'loading') {
    return (
      <p role="status" className="text-sm text-muted-foreground">
        Loading your events…
      </p>
    )
  }
  if (status === 'error') {
    return (
      <div className="space-y-2">
        <p role="alert" className="text-sm">
          We couldn't load your events.
        </p>
        <Button variant="outline" size="sm" onClick={retry}>
          Try again
        </Button>
      </div>
    )
  }
  if (!event) {
    return (
      <p className="text-sm text-muted-foreground">
        You don't manage any events, so there is no spend to show.
      </p>
    )
  }
  return <EventSpendBreakdown key={event.id} event={event} />
}

export const panel: ConsolePanel = {
  id: 'spend',
  title: 'Spend',
  order: 30,
  wide: true,
  Component: SpendPanel,
}
