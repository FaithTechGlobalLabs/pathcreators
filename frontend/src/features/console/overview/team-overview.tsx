import type { ConsolePanel } from '../registry'
import { TeamOverviewSection } from './_team-overview-view'

/** The console's first section: every team's readiness and usage (E12.S1, OPS-01). */
export const panel: ConsolePanel = {
  id: 'team-overview',
  title: 'Teams at a glance',
  order: 0,
  area: 'overview',
  Component: TeamOverviewSection,
}
