import { ChevronLeftIcon } from 'lucide-react'
import { Link } from 'react-router'

import { cn } from '../../../components/cn'
import { Alert } from '../../../components/ui/alert'
import { Countdown } from '../../../components/ui/countdown'
import { PageHeader } from '../../../components/ui/page-header'
import { focusRing } from '../../../components/ui/styles'
import { LiveStatus } from '../../../components/ui/status-dot'
import { HelpSheet } from '../../help/HelpSheet'
import type { Team, TeamPageState } from '../../teams/api'
import { formatWhen } from '../../teams/format'
import { TeamStatusBadge } from '../../teams/TeamStatusBadge'
import { useTeamWindow } from '../sections/_status-api'
import { phaseOf } from './phase'

const NOTICES: Record<NonNullable<TeamPageState['notice']>, { title: string; body: string }> = {
  registered: {
    title: 'Your team is registered.',
    body: 'An organiser will approve it before the event. Next: invite the people you’ll build with.',
  },
  joined: {
    title: 'You’ve joined the team.',
    body: 'Tell your team whether you’ll build with Creator, in the Team tab.',
  },
}

/**
 * The way back up: "‹ Your teams". A breadcrumb of one step, without the team's name again
 * (the h1 says it; a screen reader shouldn't hear it twice before the heading).
 */
function BackToTeams() {
  return (
    <nav aria-label="Breadcrumb">
      <Link
        to="/teams"
        className={cn(
          'inline-flex items-center gap-1 rounded-sm text-sm text-muted-foreground transition-colors hover:text-foreground',
          focusRing,
        )}
      >
        <ChevronLeftIcon aria-hidden="true" className="size-4" />
        Your teams
      </Link>
    </nav>
  )
}

/**
 * Where the event is, in a few words: "● Live", then the AI access line apart from it ("AI open
 * until 18:30 · 2 h 41 m left", "AI closed"). One rule everywhere (lib/status-labels).
 */
function PhaseLine({ team }: { team: Team }) {
  const approved = team.status === 'approved'
  const window = useTeamWindow(team.id, approved).data
  const phase = phaseOf(team, approved ? window : undefined)
  const zone = team.event.timezone
  return (
    <span className="flex flex-wrap items-center gap-x-3 gap-y-1" data-testid="team-phase">
      <LiveStatus status={phase.status} pulse={false}>
        {phase.label}
        {phase.startsAt && ` · starts ${formatWhen(phase.startsAt, zone)}`}
      </LiveStatus>
      {phase.ai && (
        <span className="text-sm text-muted-foreground" data-testid="team-ai-access">
          {phase.ai}
          {phase.aiClosesAt && (
            <>
              {' · '}
              <Countdown
                to={phase.aiClosesAt}
                endedText="closing now"
                warnBelowMinutes={30}
                className="font-medium text-foreground"
              />
            </>
          )}
        </span>
      )}
    </span>
  )
}

/**
 * The top of the team page: where it sits, the team's name and status, where the event is now
 * (audit T-07), and Get help with the count of open requests (T-06). Then what just happened.
 */
export function TeamHeader({ team, notice }: { team: Team; notice?: TeamPageState['notice'] }) {
  const message = notice ? NOTICES[notice] : undefined
  const canAsk = team.my_role !== 'viewer' && team.status !== 'withdrawn'
  return (
    <div className="grid gap-4">
      <PageHeader
        divider={false}
        className="pb-0"
        breadcrumbs={<BackToTeams />}
        title={team.name}
        meta={<TeamStatusBadge status={team.status} />}
        description={
          <span className="grid gap-2">
            <span>
              {team.event.name} · {team.event.timezone}
            </span>
            {team.status !== 'withdrawn' && <PhaseLine team={team} />}
          </span>
        }
        actions={canAsk ? <HelpSheet teamId={team.id} timeZone={team.event.timezone} /> : null}
      />
      {message && (
        <Alert variant="success" icon title={message.title}>
          <p className="col-start-2 text-muted-foreground">{message.body}</p>
        </Alert>
      )}
      {team.status === 'withdrawn' && (
        <Alert variant="info" icon title="This team was withdrawn.">
          <p className="col-start-2 text-muted-foreground">
            Nobody is on it any more, and its invites no longer work. Everyone can join or register
            another team until the event starts.
          </p>
        </Alert>
      )}
      {team.my_role === 'viewer' && (
        <Alert variant="info" icon title="You're viewing this team as an organiser." />
      )}
    </div>
  )
}
