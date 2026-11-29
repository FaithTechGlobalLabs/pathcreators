import { QuickStart as QuickStartContent } from '../../quick-start/QuickStart'
import { useTeam } from '../../teams/api'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'

/** What each tool is for, for someone who has never built (E11.S1, TBX-03). The words are in
 * features/quick-start/content.ts. */
function QuickStart({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  if (!team) return null
  const me = team.members.find((m) => m.user_id === team.my_user_id)
  return (
    <QuickStartContent isBuilder={me?.is_builder ?? false} isLeader={team.my_role === 'leader'} />
  )
}

export const section: TeamPageSection = {
  id: 'quick-start',
  title: 'Getting started',
  linkLabel: 'Go to Getting started',
  order: 10,
  group: 'start',
  Component: QuickStart,
}
