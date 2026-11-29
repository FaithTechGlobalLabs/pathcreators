import { UsersIcon } from 'lucide-react'
import { Link } from 'react-router'

import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { EmptyState } from '../../components/ui/empty-state'
import { errorMessage, useMyTeams, useOpenEvents, type OpenEvent, type TeamSummary } from './api'
import { formatWhen, linkClass } from './format'
import { TeamStatusBadge } from './TeamStatusBadge'

/** /teams: the teams you're on, and the events you can register a team for. */
export function MyTeamsPage() {
  return (
    <div className="space-y-10">
      <h1 className="text-2xl">Your teams</h1>
      <YourTeams />
      <RegisterList />
    </div>
  )
}

function Problem({ title, error, retry }: { title: string; error: unknown; retry: () => void }) {
  return (
    <Alert variant="destructive" role="alert">
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>
        <p>{errorMessage(error)}</p>
        <div>
          <Button variant="outline" size="sm" onClick={retry}>
            Try again
          </Button>
        </div>
      </AlertDescription>
    </Alert>
  )
}

function YourTeams() {
  const teams = useMyTeams()
  return (
    <section aria-labelledby="your-teams" className="space-y-4">
      <h2 id="your-teams" className="text-lg font-semibold">
        Teams you're on
      </h2>
      {teams.isPending && (
        <p role="status" className="text-muted-foreground">
          Loading your teams…
        </p>
      )}
      {teams.isError && (
        <Problem
          title="We couldn't load your teams."
          error={teams.error}
          retry={() => void teams.refetch()}
        />
      )}
      {teams.data?.length === 0 && (
        <EmptyState
          icon={<UsersIcon />}
          title="You're not on a team yet"
          description="Register your own team below, or ask a team leader to invite you using the email address you signed in with."
        />
      )}
      {teams.data && teams.data.length > 0 && (
        <ul className="grid gap-3" aria-label="Teams you're on">
          {teams.data.map((team) => (
            <TeamRow key={team.id} team={team} />
          ))}
        </ul>
      )}
    </section>
  )
}

function TeamRow({ team }: { team: TeamSummary }) {
  return (
    <li className="grid gap-2 rounded-lg border bg-card p-4">
      <Link to={`/teams/${team.id}`} className={`${linkClass} w-fit font-medium`}>
        {team.name}
      </Link>
      <p className="text-sm text-muted-foreground">
        {team.event.name} · starts {formatWhen(team.event.starts_at, team.event.timezone)} (
        {team.event.timezone})
      </p>
      <div className="flex flex-wrap gap-2">
        <TeamStatusBadge status={team.status} />
        {team.my_role === 'leader' && <Badge variant="outline">Team leader</Badge>}
      </div>
    </li>
  )
}

function RegisterList() {
  const events = useOpenEvents()
  return (
    <section aria-labelledby="register" className="space-y-4">
      <div className="space-y-1">
        <h2 id="register" className="text-lg font-semibold">
          Register a team
        </h2>
        <p className="text-muted-foreground">
          Leading a team? Register it for an event, then invite the people you'll build with. An
          event manager approves each team before the event.
        </p>
      </div>
      {events.isPending && (
        <p role="status" className="text-muted-foreground">
          Loading events…
        </p>
      )}
      {events.isError && (
        <Problem
          title="We couldn't load the events."
          error={events.error}
          retry={() => void events.refetch()}
        />
      )}
      {events.data?.length === 0 && (
        <p className="text-muted-foreground">
          No events are open for registration right now. Check back closer to the next build night.
        </p>
      )}
      {events.data && events.data.length > 0 && (
        <ul className="grid gap-3" aria-label="Events open for registration">
          {events.data.map((row) => (
            <EventRow key={row.event.id} row={row} />
          ))}
        </ul>
      )}
    </section>
  )
}

function EventRow({ row }: { row: OpenEvent }) {
  const { event } = row
  let action
  if (row.my_team_id) {
    action = (
      <Link to={`/teams/${row.my_team_id}`} className={linkClass}>
        You're on a team here: open your team page
      </Link>
    )
  } else if (row.full) {
    action = <p className="text-sm">This event has as many teams as it can take.</p>
  } else {
    action = (
      <Button asChild size="sm">
        <Link to={`/teams/register/${event.id}`} aria-label={`Register a team for ${event.name}`}>
          Register a team
        </Link>
      </Button>
    )
  }
  return (
    <li className="grid gap-2 rounded-lg border bg-card p-4">
      <p className="font-medium">{event.name}</p>
      <p className="text-sm text-muted-foreground">
        Starts {formatWhen(event.starts_at, event.timezone)} ({event.timezone}) · {row.teams} of{' '}
        {row.max_teams} teams · up to {event.max_team_size} people per team
      </p>
      <div>{action}</div>
    </li>
  )
}
