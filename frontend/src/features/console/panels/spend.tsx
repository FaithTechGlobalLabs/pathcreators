import { useState } from 'react'

import { EventSpendBreakdown } from '../../events/SpendBreakdown'
import { useEventSpend } from '../../events/spend'
import { SectionSkeleton } from '../layout/_states'
import { useChosenEvent } from '../layout/console-event'
import type { ConsolePanel } from '../registry'

/**
 * Console section: what the chosen event's teams cost (E13.S3, COST-03): AI so far, and hosting,
 * database and builds estimated for the AI access window, per team and for the whole event. The
 * view lives with the events feature (`events/SpendBreakdown.tsx`).
 */
export function SpendPanel() {
  const event = useChosenEvent()
  // The same query the breakdown reads: a skeleton for the first load, then the breakdown (which
  // shows its own state from then on: it retries a failed load when it mounts).
  const spend = useEventSpend(event.id)
  const [loaded, setLoaded] = useState(false)
  if (!loaded && !spend.isPending) setLoaded(true)
  if (!loaded) return <SectionSkeleton label={`Working out what ${event.name} costs`} />
  return <EventSpendBreakdown event={event} />
}

export const panel: ConsolePanel = {
  id: 'spend',
  title: 'Spend',
  order: 0,
  section: 'spend',
  Component: SpendPanel,
}
