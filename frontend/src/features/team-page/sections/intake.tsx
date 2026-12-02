import { TeamIntakeSection } from '../../intake/TeamIntakeSection'
import { useTeam } from '../../teams/api'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'

/** Intake status and the project summary (E05.S1, INT-01, INT-03). Lives in features/intake. */
function Intake({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  if (!team) return null
  return <TeamIntakeSection team={team} />
}

export const section: TeamPageSection = {
  id: 'intake',
  title: 'Intake and project',
  linkLabel: 'Go to your intake',
  order: 20,
  tab: 'team',
  column: 'side',
  Component: Intake,
  visible: (team) => team.status !== 'withdrawn',
}
