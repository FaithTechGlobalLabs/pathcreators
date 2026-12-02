import { Alert, AlertDescription, AlertTitle } from '../../../components/ui/alert'
import { useTeam, type Team } from '../../teams/api'
import { formatWhen } from '../../teams/format'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'

/** Where the team stands with its event manager (E05.S4), and why, in their words. */
function Approval({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  if (!team) return null
  const { event } = team
  const reason = team.decision_reason ?? null
  if (team.status === 'approved') {
    return (
      <div className="grid gap-3 rounded-lg border bg-card p-5">
        <p>
          Your team is approved
          {team.decided_at ? ` (${formatWhen(team.decided_at, event.timezone)})` : ''}. Builders can
          set up Claude Code as soon as the steps for it appear on this page.
        </p>
        {reason && (
          <p className="whitespace-pre-line">
            <span className="text-muted-foreground">A note from your event manager: </span>
            {reason}
          </p>
        )}
      </div>
    )
  }
  if (team.status === 'rejected') {
    return (
      <Alert variant="destructive">
        <AlertTitle>Your event manager didn't approve this team.</AlertTitle>
        <AlertDescription>
          {reason && <p className="whitespace-pre-line">{reason}</p>}
          <p>
            Your team stays registered. If you can fix this, do, then ask your event manager to look
            at it again.
          </p>
        </AlertDescription>
      </Alert>
    )
  }
  return (
    <p className="rounded-lg border bg-card p-5">
      An event manager will look at your team before the event. Builders get access to Claude Code
      once it's approved; until then everyone can get the team ready here.
    </p>
  )
}

export const section: TeamPageSection = {
  id: 'approval',
  title: 'Approval',
  linkLabel: 'Go to your team’s approval',
  order: 40,
  tab: 'team',
  column: 'side',
  Component: Approval,
  visible: (team: Team) => team.status !== 'withdrawn',
}
