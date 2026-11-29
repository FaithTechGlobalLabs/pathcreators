import type { ConsolePanel } from '../registry'
import { IntakeSummaryOverview } from './_intake-summary-view'

/** The console's second section, after the teams at a glance: who is coming (E05.S3, INT-04). */
export const panel: ConsolePanel = {
  id: 'intake-summary',
  title: 'Who is coming',
  order: 10,
  area: 'overview',
  Component: IntakeSummaryOverview,
}
