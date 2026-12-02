import type { ConsolePanel } from '../registry'
import { IntakeSummaryOverview } from './_intake-summary-view'

/** Console section "Who is coming" (E05.S3, INT-04): the event's intake answers. */
export const panel: ConsolePanel = {
  id: 'intake-summary',
  title: 'Who is coming',
  order: 0,
  section: 'people',
  Component: IntakeSummaryOverview,
}
