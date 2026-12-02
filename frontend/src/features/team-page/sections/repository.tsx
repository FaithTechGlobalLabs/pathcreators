import { RepositorySection } from '../../team-repo/RepositorySection'
import { useTeam } from '../../teams/api'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'
import { moment, useTeamClose } from './_hosting-api'

/** The team's GitHub repository and everyone's invitation (E07.S2). Lives in features/team-repo. */
function Repository({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  // The same answer the Hosting section shows, so the two never disagree (#8).
  const close = useTeamClose(teamId, team !== undefined)
  if (!team) return null
  const scheduled = close.data && !close.data.closed ? close.data.scheduled_for : null
  return <RepositorySection team={team} hostingFrom={scheduled ? moment(scheduled) : null} />
}

export const section: TeamPageSection = {
  id: 'repository',
  title: 'Repository',
  linkLabel: 'Go to your repository',
  order: 40,
  tab: 'build',
  column: 'side',
  orderFor: { leader: 5 },
  Component: Repository,
  visible: (team) => team.status === 'approved',
}
