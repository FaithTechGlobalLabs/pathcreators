import { ReadinessChecklist } from '../../readiness/ReadinessChecklist'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'

/** Your readiness checklist with live status (E11.S1, TBX-05). Lives in features/readiness. */
function Readiness({ teamId }: TeamPageSectionProps) {
  return <ReadinessChecklist teamId={teamId} />
}

export const section: TeamPageSection = {
  id: 'readiness',
  title: 'Your checklist',
  linkLabel: 'Go to your checklist',
  order: 10,
  tab: 'overview',
  Component: Readiness,
  // It's each member's own list: an event manager looking in has none.
  visible: (team) => team.my_role !== 'viewer' && team.status !== 'withdrawn',
}
