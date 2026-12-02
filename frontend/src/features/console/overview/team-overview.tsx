import type { ConsolePanel } from '../registry'
import { TeamOverviewSection } from './_team-overview-view'

/** Console section "Teams" (E12.S1, OPS-01): every team's readiness and usage. */
export const panel: ConsolePanel = {
  id: 'team-overview',
  title: 'Teams',
  order: 0,
  section: 'teams',
  Component: TeamOverviewSection,
}
