import { LockIcon, PencilIcon, TriangleAlertIcon } from 'lucide-react'
import { useEffect, type ReactNode } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router'

import { ApiError } from '../../app/auth/session'
import { NotFoundState } from '../../app/NotFound'
import { cn } from '../../components/cn'
import { Breadcrumbs } from '../../components/ui/breadcrumbs'
import { Button } from '../../components/ui/button'
import { ErrorState } from '../../components/ui/error-state'
import { PageHeader } from '../../components/ui/page-header'
import { Skeleton } from '../../components/ui/skeleton'
import { Stat } from '../../components/ui/stat'
import { focusRing } from '../../components/ui/styles'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../../components/ui/tabs'
import { Timeline, type TimelineItem } from '../../components/ui/timeline'
import { toast } from '../../components/ui/toast'
import { useTabParam } from '../../components/ui/use-tab-param'
import { errorMessage, useEvent, useEventTeams, type EventItem } from './api'
import { CapacityNotice, CapacityTable } from './CapacityNotice'
import { EventPhaseBadge } from './EventPhaseBadge'
import { EventTeams } from './EventTeams'
import { formatDateTime, formatNumber, formatShortRange, zoneLabel } from './format'
import { eventPhase, relativeTime, useNow } from './phase'
import { budget } from './spend'
import { SpendSummary } from './SpendSummary'
import { WindowControls } from './WindowControls'

/** Router state set after a save, so this page can say so (EVT-02: the warning shows on save). */
export interface SavedState {
  saved?: 'created' | 'updated'
}

const TABS = ['teams', 'schedule', 'budget'] as const

/** /events/:eventId: one event, for its managers: teams first, then schedule and budget. */
export function EventPage() {
  const { eventId = '' } = useParams()
  const event = useEvent(eventId)
  const location = useLocation()
  const navigate = useNavigate()
  const saved = (location.state as SavedState | null)?.saved

  // Say "saved" once, then drop it from the history entry so a reload doesn't say it again.
  useEffect(() => {
    if (!saved) return
    toast.success(saved === 'created' ? 'Event created' : 'Changes saved')
    void navigate(`${location.pathname}${location.search}`, { replace: true, state: null })
  }, [saved, navigate, location.pathname, location.search])

  const crumbs = (name: ReactNode) => (
    <Breadcrumbs items={[{ label: 'Events', to: '/events' }, { label: name }]} />
  )

  if (event.isPending) return <EventSkeleton />
  if (event.isError) {
    if (event.error instanceof ApiError && event.error.status === 404) {
      return (
        <NotFoundState
          title="We can't find that event"
          reason="It may have been removed, or you may not manage it. Your events are all on the events page."
          backTo="/events"
          backLabel="Go to events"
        />
      )
    }
    return (
      <div className="mx-auto w-full max-w-content">
        {crumbs('Event')}
        <ErrorState
          title="We couldn't load this event"
          reason={errorMessage(event.error)}
          primaryAction={
            <Button asChild variant="outline">
              <Link to="/events">Back to events</Link>
            </Button>
          }
        />
      </div>
    )
  }
  return <EventDetails event={event.data} breadcrumbs={crumbs(event.data.name)} />
}

function EventDetails({ event, breadcrumbs }: { event: EventItem; breadcrumbs: ReactNode }) {
  const now = useNow()
  const phase = eventPhase(event, now)
  const [tab, setTab] = useTabParam('teams', TABS)
  const teams = useEventTeams(event.id)
  const pending = teams.data?.pending ?? 0
  const warning = event.capacity.status === 'warning'

  return (
    <div className="mx-auto w-full max-w-content">
      <PageHeader
        breadcrumbs={breadcrumbs}
        title={event.name}
        meta={<EventPhaseBadge phase={phase} />}
        description={
          <>
            {formatShortRange(event.starts_at, event.ends_at, event.timezone)} ·{' '}
            {zoneLabel(event.timezone)} · <AccessLine event={event} />
          </>
        }
        actions={
          <Button asChild variant="outline">
            <Link to={`/events/${event.id}/edit`}>
              <PencilIcon aria-hidden="true" />
              Edit event
            </Link>
          </Button>
        }
      />

      <StatStrip
        event={event}
        onReview={() => {
          setTab('teams')
        }}
      />

      {warning && (
        <p
          className="mt-4 flex items-start gap-2 rounded-lg border border-warning-border bg-warning-subtle px-4 py-3 text-sm text-warning-subtle-foreground"
          data-testid="capacity-note"
        >
          <TriangleAlertIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
          <span>
            This event may need more than our AI and design accounts can serve.{' '}
            <button
              type="button"
              className={cn(
                'cursor-pointer rounded-sm font-medium underline underline-offset-4',
                focusRing,
              )}
              onClick={() => {
                setTab('budget')
              }}
            >
              See budget and capacity
            </button>
          </span>
        </p>
      )}

      <Tabs value={tab} onValueChange={setTab} className="mt-section">
        <TabsList aria-label="Event sections">
          <TabsTrigger value="teams">
            Teams
            {pending > 0 && (
              <span className="rounded-full bg-warning-subtle px-1.5 text-xs leading-5 text-warning-subtle-foreground tabular-nums">
                {pending}
                <span className="sr-only"> waiting</span>
              </span>
            )}
          </TabsTrigger>
          <TabsTrigger value="schedule">Schedule</TabsTrigger>
          <TabsTrigger value="budget">Budget</TabsTrigger>
        </TabsList>
        <TabsContent value="teams" className="pt-2">
          <EventTeams event={event} />
        </TabsContent>
        <TabsContent value="schedule" className="grid gap-section pt-2">
          <Schedule event={event} />
        </TabsContent>
        <TabsContent value="budget" className="grid gap-section pt-2">
          <SpendSummary event={event} />
          <section aria-labelledby="capacity-heading" className="grid gap-3">
            <div className="grid gap-1">
              <h2 id="capacity-heading" className="type-h3">
                Capacity
              </h2>
              <p className="text-sm text-muted-foreground">
                What this event needs if every team is full and uses its whole budget, against what
                our AI and design accounts can serve while AI access is open.
              </p>
            </div>
            <CapacityNotice capacity={event.capacity} />
            <CapacityTable capacity={event.capacity} />
          </section>
        </TabsContent>
      </Tabs>
    </div>
  )
}

/** "AI access opens in 17 days", "AI access open until 18:30", "AI access closed". */
function AccessLine({ event }: { event: EventItem }) {
  if (event.status === 'open')
    return <>AI access open until {formatDateTime(event.window_closes_at, event.timezone)}</>
  if (event.status === 'ended')
    return <>AI access {event.window_closed_early_at ? 'closed early' : 'closed'}</>
  return <>AI access opens {relativeTime(event.window_opens_at)}</>
}

/** Tighter on phones, so the four numbers fit above the fold. */
const STAT = 'max-sm:gap-1 max-sm:p-3 max-sm:[&_p.text-3xl]:text-2xl'

function StatStrip({ event, onReview }: { event: EventItem; onReview: () => void }) {
  const teams = useEventTeams(event.id)
  const data = teams.data
  const members = data?.teams.reduce(
    (sum, t) => (t.status === 'approved' || t.status === 'pending' ? sum + t.members : sum),
    0,
  )
  const builders = data?.teams.reduce(
    (sum, t) => (t.status === 'approved' || t.status === 'pending' ? sum + t.builders : sum),
    0,
  )
  const value = (n: number | undefined) =>
    n === undefined ? (
      <span
        aria-hidden="true"
        className="inline-block h-8 w-12 animate-pulse rounded-md bg-muted"
      />
    ) : (
      formatNumber(n)
    )
  return (
    <div className="grid grid-cols-2 gap-2 sm:gap-3 lg:grid-cols-4" data-testid="event-stats">
      <Stat
        className={STAT}
        label="Teams approved"
        value={value(data?.approved)}
        hint={`of ${formatNumber(event.max_teams)} places`}
      />
      <Stat
        className={STAT}
        label="Waiting for approval"
        value={value(data?.pending)}
        hint={
          data && data.pending > 0 ? (
            <button
              type="button"
              onClick={onReview}
              className={cn(
                'cursor-pointer rounded-sm font-medium text-link underline underline-offset-4',
                focusRing,
              )}
            >
              Review teams
            </button>
          ) : (
            'Nothing to review'
          )
        }
      />
      <Stat
        className={STAT}
        label="People"
        value={value(members)}
        hint={
          builders === undefined ? undefined : `${formatNumber(builders)} building with Claude Code`
        }
      />
      <Stat
        className={STAT}
        label="Spend cap per team"
        value={`$${formatNumber(event.spend_cap_usd)}`}
        hint={`${budget(event.spend.ai_budget_per_team_usd)} of it for AI`}
      />
    </div>
  )
}

function Schedule({ event }: { event: EventItem }) {
  const now = useNow()
  const tz = event.timezone
  const q = event.default_quotas
  const items: TimelineItem[] = [
    { id: 'window_opens_at', title: 'AI access opens', iso: event.window_opens_at },
    { id: 'starts_at', title: 'Event starts', iso: event.starts_at },
    { id: 'build_starts_at', title: 'Building starts', iso: event.build_starts_at },
    {
      id: 'window_closes_at',
      title: event.window_closed_early_at ? 'AI access closed early' : 'AI access closes',
      iso: event.window_closes_at,
    },
    { id: 'ends_at', title: 'Event ends', iso: event.ends_at },
  ]
    .sort((a, b) => Date.parse(a.iso) - Date.parse(b.iso))
    .map(({ id, title, iso }) => ({
      id,
      title,
      time: { dateTime: iso, label: formatDateTime(iso, tz) },
      tone: Date.parse(iso) <= now ? ('success' as const) : ('default' as const),
    }))
  const locked = event.locked_fields.length > 0
  return (
    <>
      <section aria-labelledby="schedule-heading" className="grid gap-4 md:grid-cols-2 md:gap-10">
        <div className="grid content-start gap-3">
          <h2 id="schedule-heading" className="type-h3">
            Schedule
          </h2>
          <Timeline items={items} label="Event schedule" />
          <p className="text-sm text-muted-foreground" data-testid="time-zone-note">
            Times are in the event's time zone ({tz}).
          </p>
          {locked && (
            <p className="flex items-start gap-2 text-sm text-muted-foreground">
              <LockIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
              <span>
                <span className="font-medium text-foreground">
                  Some of this event's setup is locked.
                </span>{' '}
                AI access has opened, so its times, time zone and default budgets can't change any
                more. You can still change the name, the team limits, the spend cap and how teams
                are approved.
              </span>
            </p>
          )}
        </div>
        <div className="grid content-start gap-3">
          <h2 className="type-h3">Settings</h2>
          <dl className="grid divide-y rounded-lg border bg-card text-sm">
            <Setting label="Teams">
              Up to {formatNumber(event.max_teams)} teams of up to{' '}
              {formatNumber(event.max_team_size)} people
            </Setting>
            <Setting label="Approving teams">
              {event.auto_approve_teams ? 'Automatic, up to the most teams' : 'By you'}
            </Setting>
            <Setting label="AI tokens per team">{formatNumber(q.ai_tokens)}</Setting>
            <Setting label="AI requests per team">{formatNumber(q.ai_requests)}</Setting>
            <Setting label="Design searches per team">{formatNumber(q.design_requests)}</Setting>
            <Setting label="Spend cap per team">${formatNumber(event.spend_cap_usd)}</Setting>
            <Setting label="Miro boards">
              {event.miro_mode === 'frame_per_team'
                ? "One shared board, a frame for each team (every team can see and edit every other team's frame)"
                : 'A board for each team'}
            </Setting>
          </dl>
        </div>
      </section>
      <WindowControls event={event} />
    </>
  )
}

function Setting({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid gap-1 px-4 py-3 sm:grid-cols-[12rem_1fr] sm:gap-4">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="tabular-nums">{children}</dd>
    </div>
  )
}

function EventSkeleton() {
  return (
    <div className="mx-auto grid w-full max-w-content gap-6" aria-busy="true">
      <p role="status" className="sr-only">
        Loading the event…
      </p>
      <div className="grid gap-3 border-b pb-6">
        <Skeleton className="h-4 w-32" />
        <Skeleton className="h-8 w-2/3" />
        <Skeleton className="h-4 w-1/2" />
      </div>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-28 rounded-lg" />
        ))}
      </div>
      <Skeleton className="h-10 w-full" />
      <Skeleton className="h-48 w-full rounded-lg" />
    </div>
  )
}
