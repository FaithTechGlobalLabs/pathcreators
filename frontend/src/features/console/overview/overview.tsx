import type { ConsolePanel } from '../registry'
import { EventHeaderActions } from './_event-actions'
import { OverviewSection } from './_overview-view'

/** Console section "Overview" (C-03): KPIs, what needs attention and recent activity. */
export const panel: ConsolePanel = {
  id: 'overview',
  title: 'Overview',
  order: 0,
  section: 'overview',
  Component: OverviewSection,
  Actions: EventHeaderActions,
}
