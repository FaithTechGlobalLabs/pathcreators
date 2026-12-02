import {
  ArrowRightIcon,
  CalendarIcon,
  ChevronRightIcon,
  ClipboardListIcon,
  MailOpenIcon,
  UsersIcon,
} from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'

import { cn } from '../../components/cn'
import { AvatarGroup } from '../../components/ui/avatar'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { EmptyState } from '../../components/ui/empty-state'
import { ErrorState } from '../../components/ui/error-state'
import { PageHeader } from '../../components/ui/page-header'
import { Skeleton } from '../../components/ui/skeleton'
import { focusRing } from '../../components/ui/styles'
import { DateBlock } from '../events/DateBlock'
import { formatShortRange, zoneLabel } from '../events/format'
import { eventPhase, useNow, type EventPhase } from '../events/phase'
import { useMyIntake } from '../intake/api'
import {
  errorMessage,
  useMyTeams,
  useOpenEvents,
  useTeam,
  type OpenEvent,
  type TeamSummary,
} from './api'
import { TeamStatusBadge } from './TeamStatusBadge'
import { intakeOf, nextActionOf } from './upcoming'

/**
 * /teams: your next step first (the team you're building with soonest), then your other teams,
 * the events you can register a team for, and past teams folded away (audit E-04).
 */
export function MyTeamsPage() {
  const teams = useMyTeams()
  const events = useOpenEvents()
  const now = useNow()

  if (teams.isPending) return <PageSkeleton />

  const header = (
    <PageHeader
      title="Your teams"
      description="Where you're building, what to do next, and events you can register a team for."
    />
  )
  if (teams.isError) {
    return (
      <div className="mx-auto w-full max-w-content">
        {header}
        <ErrorState
          headingLevel={2}
          title="We couldn't load your teams"
          reason={errorMessage(teams.error)}
          primaryAction={
            <Button variant="outline" onClick={() => void teams.refetch()}>
              Try again
            </Button>
          }
          className="py-8 sm:py-12"
        />
      </div>
    )
  }

  const byPhase: Record<EventPhase, TeamSummary[]> = { live: [], upcoming: [], past: [] }
  const ordered = [...teams.data].sort(
    (a, b) => Date.parse(a.event.starts_at) - Date.parse(b.event.starts_at),
  )
  for (const team of ordered) byPhase[eventPhase(team.event, now)].push(team)
  byPhase.past.reverse()
  const current = [...byPhase.live, ...byPhase.upcoming].filter((t) => t.status !== 'withdrawn')
  const hero = current[0]
  const others = current.slice(1)
  // Withdrawn teams that haven't happened yet sit with the past ones: nothing to do there.
  const past = [
    ...byPhase.past,
    ...[...byPhase.live, ...byPhase.upcoming].filter((t) => t.status === 'withdrawn'),
  ]
  const registerable = (events.data ?? []).filter((row) => !row.my_team_id)

  return (
    <div className="mx-auto grid w-full max-w-content gap-section">
      <div>
        {header}
        {hero ? (
          <NextStep team={hero} />
        ) : (
          <EmptyState
            headingLevel={2}
            icon={<UsersIcon />}
            title="You're not on a team yet"
            description="Open the invite your team leader sent you, or register your own team for an event below."
            action={
              <>
                {registerable.length > 0 ? (
                  <Button asChild>
                    <a href="#register">Browse events</a>
                  </Button>
                ) : null}
                <Button asChild variant="outline">
                  <Link to="/join">
                    <MailOpenIcon aria-hidden="true" />
                    Open an invite
                  </Link>
                </Button>
              </>
            }
          />
        )}
      </div>

      {others.length > 0 && (
        <Group id="teams-also" title="Also coming up">
          <ul
            aria-label="Your other teams"
            className="grid divide-y overflow-hidden rounded-lg border bg-card"
          >
            {others.map((team) => (
              <TeamRow key={team.id} team={team} phase={eventPhase(team.event, now)} />
            ))}
          </ul>
        </Group>
      )}

      <RegisterList events={events} registerable={registerable} />

      {past.length > 0 && (
        <details className="group grid gap-3">
          <summary
            className={cn(
              'flex w-fit cursor-pointer list-none items-center gap-2 rounded-sm type-h3 [&::-webkit-details-marker]:hidden',
              focusRing,
            )}
          >
            <ChevronRightIcon
              aria-hidden="true"
              className="size-4 transition-transform group-open:rotate-90"
            />
            Past teams
            <span className="rounded-full bg-muted px-2 text-xs leading-5 font-medium text-muted-foreground">
              {past.length}
            </span>
          </summary>
          <ul
            aria-label="Past teams"
            className="mt-3 grid divide-y overflow-hidden rounded-lg border bg-card"
          >
            {past.map((team) => (
              <TeamRow key={team.id} team={team} phase="past" />
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}

function Group({
  id,
  title,
  children,
  action,
}: {
  id: string
  title: string
  children: ReactNode
  action?: ReactNode
}) {
  return (
    <section aria-labelledby={id} className="grid gap-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id={id} className="type-h3">
          {title}
        </h2>
        {action}
      </div>
      {children}
    </section>
  )
}

/** The team's members, as faces. They come from the team itself (cached for its page). */
function Members({ teamId, max = 5 }: { teamId: string; max?: number }) {
  const team = useTeam(teamId)
  if (!team.data) return null
  return (
    <AvatarGroup
      people={team.data.members.map((m) => ({ name: m.display_name }))}
      max={max}
      size="sm"
      label={`${String(team.data.members.length)} ${team.data.members.length === 1 ? 'member' : 'members'}: ${team.data.members.map((m) => m.display_name).join(', ')}`}
    />
  )
}

/**
 * What this person should do next on this team. The API will say (`next_action`, TODO(api));
 * until then it is worked out from their intake and the team's status.
 */
function useNextStep(
  team: TeamSummary,
): { title: string; detail: string; label: string; href: string } | null {
  const fromApi = nextActionOf(team)
  const intake = useMyIntake(team.id, fromApi === null)
  if (fromApi) {
    return {
      title: fromApi.label,
      detail: detailFor(team),
      label: fromApi.label,
      href: fromApi.href,
    }
  }
  if (intake.isPending) return null
  const mine = intake.data
  if (mine && mine.editable && mine.status !== 'complete') {
    const left = mine.missing.length
    return {
      title: mine.status === 'not_started' ? 'Fill in your intake' : 'Finish your intake',
      detail:
        left > 0
          ? `${String(left)} ${left === 1 ? 'answer' : 'answers'} left, about ${String(Math.max(1, left))} min. It helps your team and the organisers get ready for you.`
          : 'A few short questions. It helps your team and the organisers get ready for you.',
      label: mine.status === 'not_started' ? 'Start your intake' : 'Continue your intake',
      href: `/teams/${team.id}/intake`,
    }
  }
  return {
    title:
      team.status === 'pending'
        ? 'Waiting for approval'
        : team.status === 'rejected'
          ? 'Your team wasn’t approved'
          : 'Get ready to build',
    detail: detailFor(team),
    label: team.status === 'rejected' ? 'See why' : 'Open your team page',
    href: `/teams/${team.id}`,
  }
}

function detailFor(team: TeamSummary): string {
  if (team.status === 'pending')
    return 'An event manager approves each team before the event. We’ll email you when they do.'
  if (team.status === 'rejected')
    return 'The event manager said what to change. You can fix it and ask again.'
  return 'Your team page has your checklist, your repository and your team’s board.'
}

/** The "Your next step" card: the page's one primary button. */
function NextStep({ team }: { team: TeamSummary }) {
  const step = useNextStep(team)
  const live = eventPhase(team.event) === 'live'
  if (!step) return <Skeleton className="h-56 rounded-xl" />
  return (
    <section
      aria-labelledby="next-step"
      className="grid gap-5 rounded-xl border border-border-strong bg-surface-raised p-card shadow-e1 sm:grid-cols-[auto_1fr]"
      data-testid="next-step"
    >
      <DateBlock
        iso={team.event.starts_at}
        timeZone={team.event.timezone}
        className="max-sm:hidden"
      />
      <div className="grid min-w-0 gap-4">
        <div className="grid gap-1">
          <p className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
            <span>{live ? 'On now' : 'Your next step'}</span>
          </p>
          <h2 id="next-step" className="type-h2">
            {step.title}
          </h2>
          <p className="max-w-prose text-sm text-muted-foreground">{step.detail}</p>
        </div>
        <div className="grid gap-2 rounded-lg border bg-card p-4 sm:flex sm:items-center sm:justify-between">
          <div className="grid min-w-0 gap-1">
            <p className="flex flex-wrap items-center gap-2">
              <Link
                to={`/teams/${team.id}`}
                className={cn(
                  'rounded-sm font-medium underline-offset-4 hover:underline',
                  focusRing,
                )}
              >
                {team.name}
              </Link>
              {team.my_role === 'leader' && <Badge variant="outline">Team leader</Badge>}
              <TeamStatusBadge status={team.status} />
            </p>
            <p className="text-sm text-muted-foreground">
              {team.event.name} ·{' '}
              {formatShortRange(team.event.starts_at, team.event.ends_at, team.event.timezone)} ·{' '}
              {zoneLabel(team.event.timezone)}
            </p>
          </div>
          <Members teamId={team.id} />
        </div>
        <div>
          <Button asChild size="lg" className="max-sm:w-full">
            <Link to={step.href}>
              {step.label}
              <ArrowRightIcon aria-hidden="true" />
            </Link>
          </Button>
        </div>
      </div>
    </section>
  )
}

/** A team in a list: the whole row opens its page. */
function TeamRow({ team, phase }: { team: TeamSummary; phase: EventPhase }) {
  const intake = intakeOf(team)
  return (
    <li className="group relative flex items-center gap-4 p-4 transition-colors hover:bg-hover">
      <DateBlock
        iso={team.event.starts_at}
        timeZone={team.event.timezone}
        size="sm"
        muted={phase === 'past'}
      />
      <div className="grid min-w-0 flex-1 gap-1">
        <Link
          to={`/teams/${team.id}`}
          className={cn(
            'w-fit rounded-sm font-medium after:absolute after:inset-0 after:content-[""]',
            focusRing,
          )}
        >
          {team.name}
        </Link>
        <p className="text-sm text-muted-foreground">
          {team.event.name} ·{' '}
          {formatShortRange(team.event.starts_at, team.event.ends_at, team.event.timezone)}
        </p>
        <div className="mt-1 flex flex-wrap items-center gap-2">
          <TeamStatusBadge status={team.status} />
          {team.my_role === 'leader' && <Badge variant="outline">Team leader</Badge>}
          {/* TODO(api): `my_intake` arrives with ux/backend-apis. */}
          {intake && intake.editable && intake.status !== 'complete' && (
            <Badge variant="warning">
              <ClipboardListIcon aria-hidden="true" />
              Intake {intake.status === 'not_started' ? 'not started' : 'unfinished'}
            </Badge>
          )}
        </div>
      </div>
      {phase !== 'past' && (
        <span className="hidden sm:block">
          <Members teamId={team.id} max={4} />
        </span>
      )}
      <ChevronRightIcon
        aria-hidden="true"
        className="size-4 shrink-0 text-muted-foreground transition-transform group-hover:translate-x-0.5"
      />
    </li>
  )
}

function RegisterList({
  events,
  registerable,
}: {
  events: ReturnType<typeof useOpenEvents>
  registerable: OpenEvent[]
}) {
  return (
    <Group id="register" title="Register a team">
      <p className="-mt-1 max-w-prose text-sm text-muted-foreground">
        Leading a team? Register it for an event, then invite the people you'll build with. An event
        manager approves each team before the event.
      </p>
      {events.isPending && <Skeleton className="h-20 rounded-lg" />}
      {events.isError && (
        <ErrorState
          headingLevel={3}
          title="We couldn't load the events"
          reason={errorMessage(events.error)}
          primaryAction={
            <Button variant="outline" onClick={() => void events.refetch()}>
              Try again
            </Button>
          }
          className="py-6 sm:py-8"
        />
      )}
      {events.data && registerable.length === 0 && (
        <EmptyState
          headingLevel={3}
          icon={<CalendarIcon />}
          title="No events to register for right now"
          description="Check back closer to the next build night."
          className="p-6"
        />
      )}
      {registerable.length > 0 && (
        <ul
          aria-label="Events open for registration"
          className="grid divide-y overflow-hidden rounded-lg border bg-card"
        >
          {registerable.map((row) => (
            <EventRow key={row.event.id} row={row} />
          ))}
        </ul>
      )}
    </Group>
  )
}

function EventRow({ row }: { row: OpenEvent }) {
  const { event } = row
  return (
    <li className="flex flex-wrap items-center gap-4 p-4 sm:flex-nowrap">
      <DateBlock iso={event.starts_at} timeZone={event.timezone} size="sm" />
      <div className="grid min-w-0 flex-1 gap-1">
        <p className="font-medium">{event.name}</p>
        <p className="text-sm text-muted-foreground">
          {formatShortRange(event.starts_at, event.ends_at, event.timezone)} ·{' '}
          {zoneLabel(event.timezone)} · {row.teams} of {row.max_teams} teams · up to{' '}
          {event.max_team_size} per team
        </p>
      </div>
      {row.full ? (
        <Badge variant="neutral">Full</Badge>
      ) : (
        <Button asChild variant="outline" size="sm" className="max-sm:w-full max-sm:h-11">
          <Link to={`/teams/register/${event.id}`} aria-label={`Register a team for ${event.name}`}>
            Register a team
          </Link>
        </Button>
      )}
    </li>
  )
}

function PageSkeleton() {
  return (
    <div className="mx-auto grid w-full max-w-content gap-6" aria-busy="true">
      <p role="status" className="sr-only">
        Loading your teams…
      </p>
      <div className="grid gap-2 border-b pb-6">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-4 w-80" />
      </div>
      <Skeleton className="h-56 rounded-xl" />
      <Skeleton className="h-5 w-40" />
      <Skeleton className="h-20 rounded-lg" />
    </div>
  )
}
