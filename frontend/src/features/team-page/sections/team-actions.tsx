import { useTeam, withdrawTeam } from '../../teams/api'
import { ConfirmDialog } from '../../teams/ConfirmDialog'
import { useTeamUpdate } from '../../teams/useTeamUpdate'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'

/** The leader can withdraw the team before the event (REG-06). */
function WithdrawTeam({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  const { client, stored } = useTeamUpdate(teamId)
  if (!team) return null
  return (
    <div className="max-w-2xl space-y-3">
      <p>
        If your team can't take part after all, withdraw it. Everyone leaves the team, its invites
        stop working, and we email each member to let them know. They can join or register another
        team until the event starts. This can't be undone.
      </p>
      <ConfirmDialog
        trigger="Withdraw team"
        triggerVariant="destructive"
        title={`Withdraw ${team.name}?`}
        description="Everyone leaves the team and gets an email about it. You can't undo this."
        confirmLabel="Withdraw team"
        pendingLabel="Withdrawing…"
        destructive
        onConfirm={async () => {
          stored(await withdrawTeam(client, teamId))
        }}
      />
    </div>
  )
}

export const section: TeamPageSection = {
  id: 'withdraw',
  title: 'Withdraw your team',
  linkLabel: 'Go to Withdraw your team',
  order: 10,
  group: 'settings',
  Component: WithdrawTeam,
  visible: (team) => team.permissions.manage && team.permissions.changes_open,
}
