import { PencilIcon } from 'lucide-react'
import { Link, useLocation, useParams } from 'react-router'

import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { errorMessage, useEvent, type EventItem } from './api'
import { CapacityNotice, CapacityTable } from './CapacityNotice'
import { EventStatusBadge } from './EventStatusBadge'
import { EventTeams } from './EventTeams'
import { formatDateTime, formatNumber } from './format'
import { linkClass } from './helpers'
import { SpendSummary } from './SpendSummary'
import { WindowControls } from './WindowControls'

/** Router state set after a save, so this page can say so (EVT-02: the warning shows on save). */
export interface SavedState {
  saved?: 'created' | 'updated'
}

/** /events/:eventId: one event, its capacity estimate, and a way to edit it. */
export function EventPage() {
  const { eventId = '' } = useParams()
  const event = useEvent(eventId)
  const saved = (useLocation().state as SavedState | null)?.saved

  return (
    <section className="space-y-6">
      <p>
        <Link to="/events" className={linkClass}>
          Back to events
        </Link>
      </p>
      {event.isPending && (
        <p role="status" className="text-muted-foreground">
          Loading the event…
        </p>
      )}
      {event.isError && (
        <Alert variant="destructive" role="alert">
          <AlertTitle>We couldn't load this event.</AlertTitle>
          <AlertDescription>
            <p>{errorMessage(event.error)}</p>
          </AlertDescription>
        </Alert>
      )}
      {event.data && <EventDetails event={event.data} saved={saved} />}
    </section>
  )
}

function EventDetails({ event, saved }: { event: EventItem; saved?: SavedState['saved'] }) {
  const q = event.default_quotas
  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl">{event.name}</h1>
          <EventStatusBadge status={event.status} />
        </div>
        <Button asChild variant="outline">
          <Link to={`/events/${event.id}/edit`}>
            <PencilIcon aria-hidden="true" />
            Edit event
          </Link>
        </Button>
      </div>

      {saved && (
        <Alert variant="success">
          <AlertTitle>{saved === 'created' ? 'Event created.' : 'Changes saved.'}</AlertTitle>
        </Alert>
      )}
      {event.locked_fields.length > 0 && (
        <Alert variant="info">
          <AlertTitle>Some of this event's setup is locked</AlertTitle>
          <AlertDescription>
            <p>
              AI access has opened, so its times, time zone and default budgets can't change any
              more. You can still change the name, the team limits, the spend cap and how teams are
              approved.
            </p>
          </AlertDescription>
        </Alert>
      )}

      <CapacityNotice capacity={event.capacity} />

      <div className="grid gap-8 md:grid-cols-2">
        <div className="space-y-3">
          <h2 className="text-lg font-semibold">When</h2>
          <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-2">
            <dt className="text-muted-foreground">Starts</dt>
            <dd>{formatDateTime(event.starts_at, event.timezone)}</dd>
            <dt className="text-muted-foreground">Building starts</dt>
            <dd>{formatDateTime(event.build_starts_at, event.timezone)}</dd>
            <dt className="text-muted-foreground">Ends</dt>
            <dd>{formatDateTime(event.ends_at, event.timezone)}</dd>
            <dt className="text-muted-foreground">AI access opens</dt>
            <dd>{formatDateTime(event.window_opens_at, event.timezone)}</dd>
            <dt className="text-muted-foreground">AI access closes</dt>
            <dd>
              {formatDateTime(event.window_closes_at, event.timezone)}
              {event.window_closed_early_at && ' (closed early)'}
            </dd>
          </dl>
          <p className="text-sm text-muted-foreground" data-testid="time-zone-note">
            Times are in the event's time zone ({event.timezone}).
          </p>
        </div>
        <div className="space-y-3">
          <h2 className="text-lg font-semibold">Teams and budgets</h2>
          <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-2">
            <dt className="text-muted-foreground">Teams</dt>
            <dd>
              Up to {formatNumber(event.max_teams)} teams of up to{' '}
              {formatNumber(event.max_team_size)} people
            </dd>
            <dt className="text-muted-foreground">AI tokens per team</dt>
            <dd>{formatNumber(q.ai_tokens)}</dd>
            <dt className="text-muted-foreground">AI requests per team</dt>
            <dd>{formatNumber(q.ai_requests)}</dd>
            <dt className="text-muted-foreground">Design searches per team</dt>
            <dd>{formatNumber(q.design_requests)}</dd>
            <dt className="text-muted-foreground">Spend cap per team</dt>
            <dd>${formatNumber(event.spend_cap_usd)}</dd>
            <dt className="text-muted-foreground">Approving teams</dt>
            <dd>{event.auto_approve_teams ? 'Automatic, up to the most teams' : 'By you'}</dd>
            <dt className="text-muted-foreground">Miro boards</dt>
            <dd>
              {event.miro_mode === 'frame_per_team'
                ? "One shared board, a frame for each team (every team can see and edit every other team's frame)"
                : 'A board for each team'}
            </dd>
          </dl>
        </div>
      </div>

      <SpendSummary event={event} />

      <WindowControls event={event} />

      <EventTeams event={event} />

      <div className="space-y-3">
        <h2 className="text-lg font-semibold">Capacity</h2>
        <p className="text-sm text-muted-foreground">
          What this event needs if every team is full and uses its whole budget, against what our AI
          and design accounts can serve while AI access is open.
        </p>
        <CapacityTable capacity={event.capacity} />
      </div>
    </>
  )
}
