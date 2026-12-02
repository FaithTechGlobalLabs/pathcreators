import { CalendarIcon, CalendarPlusIcon, ChevronRightIcon, TriangleAlertIcon } from 'lucide-react'
import { Link } from 'react-router'

import { useCurrentUser } from '../../app/auth/session'
import { cn } from '../../components/cn'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { EmptyState } from '../../components/ui/empty-state'
import { ErrorState } from '../../components/ui/error-state'
import { PageHeader } from '../../components/ui/page-header'
import { SegmentedControl } from '../../components/ui/segmented-control'
import { Skeleton } from '../../components/ui/skeleton'
import { focusRing } from '../../components/ui/styles'
import { useTabParam } from '../../components/ui/use-tab-param'
import { errorMessage, useEvents, type EventItem } from './api'
import { DateBlock } from './DateBlock'
import { EventPhaseBadge } from './EventPhaseBadge'
import { formatNumber, formatShortRange, zoneLabel } from './format'
import { canCreateEvents, overCapacity } from './helpers'
import { eventPhase, PHASE_LABELS, useNow, type EventPhase } from './phase'

const PHASES = ['live', 'upcoming', 'past'] as const

/** /events: the events you manage, split into live, upcoming and past. */
export function EventsPage() {
  const user = useCurrentUser()
  const events = useEvents()
  const canCreate = canCreateEvents(user)
  const createButton = canCreate && (
    <Button asChild>
      <Link to="/events/new">
        <CalendarPlusIcon aria-hidden="true" />
        New event
      </Link>
    </Button>
  )

  return (
    <div className="mx-auto w-full max-w-content">
      <PageHeader
        title="Events"
        description="The events you manage: approve teams, watch AI access and keep an eye on what they cost."
        actions={createButton}
      />
      {events.isPending && <EventsSkeleton />}
      {events.isError && (
        <ErrorState
          headingLevel={2}
          title="We couldn't load your events"
          reason={errorMessage(events.error)}
          primaryAction={
            <Button variant="outline" onClick={() => void events.refetch()}>
              Try again
            </Button>
          }
          className="py-8 sm:py-12"
        />
      )}
      {events.data?.length === 0 && (
        <EmptyState
          headingLevel={2}
          icon={<CalendarPlusIcon />}
          title="No events yet"
          description={
            canCreate
              ? 'Create the first one: its dates, when AI access opens, and how many teams can join.'
              : "You don't manage any events yet. Ask a FaithTech admin to add you to one."
          }
          action={createButton}
        />
      )}
      {events.data && events.data.length > 0 && (
        <EventGroups events={events.data} canCreate={canCreate} />
      )}
    </div>
  )
}

function EventGroups({ events, canCreate }: { events: EventItem[]; canCreate: boolean }) {
  const now = useNow()
  const grouped: Record<EventPhase, EventItem[]> = { live: [], upcoming: [], past: [] }
  for (const event of events) grouped[eventPhase(event, now)].push(event)
  // Soonest first; past events most recent first.
  grouped.past.reverse()
  const fallback: EventPhase =
    grouped.live.length > 0 ? 'live' : grouped.upcoming.length > 0 ? 'upcoming' : 'past'
  const [show, setShow] = useTabParam<EventPhase>(fallback, PHASES, 'show')
  const shown = grouped[show]

  return (
    <div className="grid gap-4">
      <SegmentedControl
        label="Show events"
        value={show}
        onValueChange={setShow}
        options={[
          { value: 'live', label: PHASE_LABELS.live, count: grouped.live.length },
          { value: 'upcoming', label: PHASE_LABELS.upcoming, count: grouped.upcoming.length },
          { value: 'past', label: PHASE_LABELS.past, count: grouped.past.length },
        ]}
      />
      {shown.length === 0 ? (
        <EmptyState
          headingLevel={2}
          icon={<CalendarIcon />}
          title={
            show === 'live'
              ? 'Nothing is on right now'
              : show === 'upcoming'
                ? 'No upcoming events'
                : 'No ended events yet'
          }
          description={
            show === 'past'
              ? 'Events show here once they end, with what their teams built and spent.'
              : canCreate
                ? 'Create the next one when you have a date.'
                : 'Events you manage show here once a FaithTech admin adds you to them.'
          }
          action={
            canCreate && show !== 'past' ? (
              <Button asChild variant="outline">
                <Link to="/events/new">New event</Link>
              </Button>
            ) : undefined
          }
        />
      ) : (
        <ul
          aria-label="Your events"
          className="grid divide-y overflow-hidden rounded-lg border bg-card"
        >
          {shown.map((event) => (
            <EventRow key={event.id} event={event} phase={show} />
          ))}
        </ul>
      )}
    </div>
  )
}

/** One event: the whole row opens it (the name is the link; it covers the row). */
function EventRow({ event, phase }: { event: EventItem; phase: EventPhase }) {
  const { counts } = event
  const waiting = counts.teams.pending
  const help = phase === 'past' ? 0 : counts.attention.open_help_requests
  return (
    <li className="group relative flex items-center gap-4 p-4 transition-colors hover:bg-hover">
      <DateBlock iso={event.starts_at} timeZone={event.timezone} muted={phase === 'past'} />
      <div className="grid min-w-0 flex-1 gap-1">
        <Link
          to={`/events/${event.id}`}
          className={cn(
            'w-fit min-w-0 rounded-sm font-medium text-foreground after:absolute after:inset-0 after:content-[""]',
            focusRing,
          )}
        >
          {event.name}
        </Link>
        <p className="text-sm text-muted-foreground">
          {formatShortRange(event.starts_at, event.ends_at, event.timezone)} ·{' '}
          {zoneLabel(event.timezone)}
        </p>
        <div className="mt-1 flex flex-wrap items-center gap-2">
          <EventPhaseBadge phase={phase} />
          {waiting > 0 && (
            <Badge variant="warning">{formatNumber(waiting)} waiting for approval</Badge>
          )}
          {help > 0 && (
            <Badge variant="info">
              {formatNumber(help)} open help {help === 1 ? 'request' : 'requests'}
            </Badge>
          )}
          {overCapacity(event) && (
            <Badge variant="warning">
              <TriangleAlertIcon aria-hidden="true" />
              Over capacity
            </Badge>
          )}
        </div>
      </div>
      <div className="hidden shrink-0 text-right text-sm sm:block">
        <p>
          <span className="font-medium tabular-nums">{formatNumber(counts.teams.approved)}</span>{' '}
          <span className="text-muted-foreground">of {formatNumber(event.max_teams)} teams</span>
        </p>
        <p className="text-muted-foreground">
          {formatNumber(counts.members)} {counts.members === 1 ? 'person' : 'people'}
        </p>
      </div>
      <ChevronRightIcon
        aria-hidden="true"
        className="size-4 shrink-0 text-muted-foreground transition-transform group-hover:translate-x-0.5"
      />
    </li>
  )
}

function EventsSkeleton() {
  return (
    <div className="grid gap-4" aria-busy="true">
      <p role="status" className="sr-only">
        Loading events…
      </p>
      <Skeleton className="h-9 w-64" />
      <div className="grid divide-y rounded-lg border">
        {[0, 1, 2].map((i) => (
          <div key={i} className="flex items-center gap-4 p-4">
            <Skeleton className="size-14 rounded-lg" />
            <div className="grid flex-1 gap-2">
              <Skeleton className="h-4 w-1/2" />
              <Skeleton className="h-3 w-1/3" />
              <Skeleton className="h-5 w-24 rounded-full" />
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}
