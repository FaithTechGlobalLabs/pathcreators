import { useQueryClient } from '@tanstack/react-query'
import { UsersIcon } from 'lucide-react'
import { useState } from 'react'

import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { EmptyState } from '../../components/ui/empty-state'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '../../components/ui/table'
import { TeamStatusBadge } from '../teams/TeamStatusBadge'
import { AccessDialog, OffTeamSuspensions, PausedNote, TeamMembers } from './AccessControls'
import {
  errorMessage,
  eventTeamsQueryKey,
  useEventAccess,
  useEventTeams,
  type EventItem,
  type EventTeam,
} from './api'
import { DecisionDialog } from './DecisionDialog'
import { formatDateTime, formatNumber } from './format'

function plural(count: number, one: string, many: string): string {
  return `${formatNumber(count)} ${count === 1 ? one : many}`
}

/** What happened to the team, and when, in the event's time zone. */
function decisionLine(team: EventTeam, timeZone: string): string | null {
  if (team.status === 'withdrawn' && team.withdrawn_at)
    return `Withdrawn by the leader, ${formatDateTime(team.withdrawn_at, timeZone)}`
  if (!team.decided_at || team.status === 'pending') return null
  const when = formatDateTime(team.decided_at, timeZone)
  if (team.auto_approved) return `Approved automatically, ${when}`
  const who = team.decided_by_name ?? 'an event manager'
  return `${team.status === 'approved' ? 'Approved' : 'Rejected'} by ${who}, ${when}`
}

/**
 * The event's teams for its managers (E05.S4): approve or reject each one with a reason.
 * Waiting teams come first. Approving gives a team's builders access to Claude Code.
 * Managers can also suspend and restore AI access for a team or one of its builders (GW-08):
 * the members open under each team.
 */
export function EventTeams({ event }: { event: EventItem }) {
  const client = useQueryClient()
  const teams = useEventTeams(event.id)
  const access = useEventAccess(event.id)
  const [announcement, setAnnouncement] = useState('')
  const accessOf = new Map((access.data?.teams ?? []).map((t) => [t.team_id, t]))

  const onDecided = (team: EventTeam) => {
    setAnnouncement(
      team.status === 'approved'
        ? `${team.name} is approved. We've emailed the team leader.`
        : `${team.name} was rejected. We've emailed the team leader your reason.`,
    )
    void client.invalidateQueries({ queryKey: eventTeamsQueryKey(event.id) })
  }

  return (
    <section aria-labelledby="event-teams-heading" className="space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="event-teams-heading" className="text-lg font-semibold">
          Teams
        </h2>
        {teams.data && (
          <p className="text-sm text-muted-foreground" data-testid="approval-count">
            {formatNumber(teams.data.approved)} of {formatNumber(teams.data.max_teams)} approved ·{' '}
            {formatNumber(teams.data.pending)} waiting
          </p>
        )}
      </div>
      <p className="text-sm text-muted-foreground">
        {event.auto_approve_teams
          ? `Teams are approved automatically as they register, up to ${formatNumber(event.max_teams)}. You can still reject a team.`
          : 'You approve each team. Its builders get access to Claude Code once it is approved.'}
      </p>
      <p role="status" aria-live="polite" className="text-sm font-medium">
        {announcement}
      </p>

      {teams.isPending && (
        <p role="status" className="text-muted-foreground">
          Loading the teams…
        </p>
      )}
      {teams.isError && (
        <Alert variant="destructive" role="alert">
          <AlertTitle>We couldn't load the teams.</AlertTitle>
          <AlertDescription>
            <p>{errorMessage(teams.error)}</p>
          </AlertDescription>
        </Alert>
      )}
      {teams.data && !teams.data.decisions_open && (
        <Alert variant="info">
          <AlertTitle>This event has ended, so teams can't be approved or rejected.</AlertTitle>
        </Alert>
      )}
      {teams.data?.teams.length === 0 && (
        <EmptyState
          icon={<UsersIcon />}
          title="No teams yet"
          description="Teams appear here as their leaders register them."
        />
      )}
      {teams.data && teams.data.teams.length > 0 && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Team</TableHead>
              <TableHead>Leader</TableHead>
              <TableHead>People</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>
                <span className="sr-only">Actions</span>
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {teams.data.teams.map((team) => {
              const line = decisionLine(team, event.timezone)
              const open = teams.data.decisions_open && team.status !== 'withdrawn'
              const ai = accessOf.get(team.id)
              return (
                <TableRow key={team.id} data-testid={`team-row-${team.id}`}>
                  <TableCell className="space-y-1 align-top">
                    <p className="font-medium">{team.name}</p>
                    {ai && ai.members.length > 0 && (
                      <TeamMembers
                        eventId={event.id}
                        team={ai}
                        timeZone={event.timezone}
                        onChanged={setAnnouncement}
                      />
                    )}
                  </TableCell>
                  <TableCell>{team.leader_name}</TableCell>
                  <TableCell>
                    {plural(team.members, 'person', 'people')},{' '}
                    {plural(team.builders, 'builder', 'builders')}
                  </TableCell>
                  <TableCell className="space-y-1">
                    <TeamStatusBadge status={team.status} />
                    {line && <p className="text-xs text-muted-foreground">{line}</p>}
                    {ai && <PausedNote suspension={ai.suspension} timeZone={event.timezone} />}
                    {team.decision_reason && (
                      <p className="max-w-prose text-xs whitespace-pre-line">
                        <span className="text-muted-foreground">
                          {team.status === 'rejected' ? 'Reason: ' : 'Note: '}
                        </span>
                        {team.decision_reason}
                      </p>
                    )}
                  </TableCell>
                  <TableCell>
                    <div className="flex flex-wrap justify-end gap-2">
                      {open && team.status !== 'approved' && (
                        <DecisionDialog team={team} decision="approve" onDecided={onDecided} />
                      )}
                      {open && team.status !== 'rejected' && (
                        <DecisionDialog team={team} decision="reject" onDecided={onDecided} />
                      )}
                      {ai && (team.status === 'approved' || ai.suspension) && (
                        <AccessDialog
                          target={{ eventId: event.id, teamId: team.id }}
                          name={team.name}
                          suspended={ai.suspension !== null}
                          isTeam
                          onChanged={setAnnouncement}
                        />
                      )}
                    </div>
                  </TableCell>
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
      )}
      {access.data && (
        <OffTeamSuspensions
          eventId={event.id}
          people={access.data.off_team}
          timeZone={event.timezone}
          onChanged={setAnnouncement}
        />
      )}
    </section>
  )
}
