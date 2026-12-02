import { HelpPanel } from '../../help/HelpPanel'
import { useTeam } from '../../teams/api'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'

/**
 * **Get help** in the Help tab (E11.S2, TBX-04): the same form and requests as the drawer that
 * the header's Get help button opens, for someone who came to the tab.
 */
function GetHelp({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  if (!team) return null
  return (
    <div className="max-w-2xl">
      <HelpPanel teamId={teamId} timeZone={team.event.timezone} />
    </div>
  )
}

export const section: TeamPageSection = {
  id: 'get-help',
  title: 'Get help',
  linkLabel: 'Go to Get help',
  order: 10,
  tab: 'help',
  Component: GetHelp,
  visible: (team) => team.my_role !== 'viewer' && team.status !== 'withdrawn',
}
