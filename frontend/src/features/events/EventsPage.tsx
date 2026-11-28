import { CalendarPlusIcon } from 'lucide-react'
import { Link } from 'react-router'

import { useCurrentUser } from '../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { EmptyState } from '../../components/ui/empty-state'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '../../components/ui/table'
import { cn } from '../../components/cn'
import { errorMessage, useEvents, type Capacity, type EventItem } from './api'
import { EventStatusBadge } from './EventStatusBadge'
import { formatDateTime, formatNumber, formatRange } from './format'
import { canCreateEvents, linkClass } from './helpers'

/** /events: the events you manage. */
export function EventsPage() {
  const user = useCurrentUser()
  const events = useEvents()
  const canCreate = canCreateEvents(user)
  const createButton = canCreate && (
    <Button asChild>
      <Link to="/events/new">
        <CalendarPlusIcon aria-hidden="true" />
        Create an event
      </Link>
    </Button>
  )

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-2xl">Events</h1>
        {events.data && events.data.length > 0 && createButton}
      </div>

      {events.isPending && (
        <p role="status" className="text-muted-foreground">
          Loading events…
        </p>
      )}
      {events.isError && (
        <Alert variant="destructive" role="alert">
          <AlertTitle>We couldn't load your events.</AlertTitle>
          <AlertDescription>
            <p>{errorMessage(events.error)}</p>
            <div>
              <Button variant="outline" size="sm" onClick={() => void events.refetch()}>
                Try again
              </Button>
            </div>
          </AlertDescription>
        </Alert>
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
        <>
          {/* Phones get a list; a six-column table would only scroll sideways. */}
          <ul className="grid gap-3 md:hidden" aria-label="Your events">
            {events.data.map((event) => (
              <li key={event.id} className="grid gap-2 rounded-lg border bg-card p-4">
                <Link to={`/events/${event.id}`} className={cn(linkClass, 'w-fit font-medium')}>
                  {event.name}
                </Link>
                <p className="text-sm text-muted-foreground">
                  Starts {formatDateTime(event.starts_at, event.timezone)} ({event.timezone}) ·{' '}
                  {teamsLabel(event)}
                </p>
                <div className="flex flex-wrap gap-2">
                  <EventStatusBadge status={event.status} />
                  <CapacityBadge capacity={event.capacity} />
                </div>
              </li>
            ))}
          </ul>
          <div className="hidden md:block">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Event</TableHead>
                  <TableHead>Starts (event time)</TableHead>
                  <TableHead>AI access</TableHead>
                  <TableHead>Teams</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Capacity</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {events.data.map((event) => (
                  <TableRow key={event.id}>
                    <TableCell>
                      <Link to={`/events/${event.id}`} className={linkClass}>
                        {event.name}
                      </Link>
                    </TableCell>
                    <TableCell className="whitespace-nowrap">
                      {formatDateTime(event.starts_at, event.timezone)}
                    </TableCell>
                    <TableCell>
                      {formatRange(event.window_opens_at, event.window_closes_at, event.timezone)}
                    </TableCell>
                    <TableCell className="whitespace-nowrap">{teamsLabel(event)}</TableCell>
                    <TableCell>
                      <EventStatusBadge status={event.status} />
                    </TableCell>
                    <TableCell>
                      <CapacityBadge capacity={event.capacity} />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </>
      )}
    </section>
  )
}

function teamsLabel(event: EventItem): string {
  return `${formatNumber(event.max_teams)} teams of ${formatNumber(event.max_team_size)}`
}

function CapacityBadge({ capacity }: { capacity: Capacity }) {
  if (capacity.status === 'warning') return <Badge variant="warning">Over capacity</Badge>
  if (capacity.status === 'unknown') return <Badge variant="outline">Capacity not checked</Badge>
  return <Badge variant="success">Capacity fits</Badge>
}
