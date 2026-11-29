import { Link } from 'react-router'

import { Alert, AlertDescription, AlertTitle } from '../../../components/ui/alert'
import type { Team, TeamPageState } from '../../teams/api'
import { formatWhen, linkClass } from '../../teams/format'
import { TeamStatusBadge } from '../../teams/TeamStatusBadge'

const NOTICES: Record<NonNullable<TeamPageState['notice']>, { title: string; body: string }> = {
  registered: {
    title: 'Your team is registered.',
    body: 'An event manager will approve it before the event. Next: invite the people you’ll build with.',
  },
  joined: {
    title: 'You’ve joined the team.',
    body: 'Tell your team whether you’ll build with Claude Code, below.',
  },
}

/** The top of the team page: name, event, status, and what just happened. */
export function TeamHeader({ team, notice }: { team: Team; notice?: TeamPageState['notice'] }) {
  const { event } = team
  const message = notice ? NOTICES[notice] : undefined
  return (
    <header className="space-y-4">
      <p>
        <Link to="/teams" className={linkClass}>
          Back to your teams
        </Link>
      </p>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl">{team.name}</h1>
        <TeamStatusBadge status={team.status} />
      </div>
      <p className="text-muted-foreground">
        {event.name} · starts {formatWhen(event.starts_at, event.timezone)} ({event.timezone})
      </p>
      {message && (
        <Alert variant="success">
          <AlertTitle>{message.title}</AlertTitle>
          <AlertDescription>
            <p>{message.body}</p>
          </AlertDescription>
        </Alert>
      )}
      {team.status === 'withdrawn' && (
        <Alert variant="info">
          <AlertTitle>This team was withdrawn.</AlertTitle>
          <AlertDescription>
            <p>
              Nobody is on it any more, and its invites no longer work. Everyone can join or
              register another team until the event starts.
            </p>
          </AlertDescription>
        </Alert>
      )}
      {team.my_role === 'viewer' && (
        <Alert variant="info">
          <AlertTitle>You're viewing this team as an event manager.</AlertTitle>
        </Alert>
      )}
    </header>
  )
}
