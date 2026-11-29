import { RepositorySection } from '../../team-repo/RepositorySection'
import { useTeam } from '../../teams/api'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'

/** The team's GitHub repository and everyone's invitation (E07.S2). Lives in features/team-repo. */
function Repository({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  if (!team) return null
  return <RepositorySection team={team} />
}

export const section: TeamPageSection = {
  id: 'repository',
  title: 'Repository',
  order: 17,
  Component: Repository,
  visible: (team) => team.status === 'approved',
}
