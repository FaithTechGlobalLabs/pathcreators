import type { ConsolePanel } from '../registry'
import { IntakeSummaryOverview } from './_intake-summary-view'

/** The console's first screen: who is coming to the chosen event (E05.S3, INT-04). */
export const panel: ConsolePanel = {
  id: 'intake-summary',
  title: 'Who is coming',
  order: 0,
  area: 'overview',
  Component: IntakeSummaryOverview,
}
