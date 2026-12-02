import {
  BellRingIcon,
  CircleCheckIcon,
  CoinsIcon,
  LifeBuoyIcon,
  UserPlusIcon,
  UsersIcon,
} from 'lucide-react'
import { useId, type ReactNode } from 'react'
import { Link } from 'react-router'

import { cn } from '../../../components/cn'
import { Skeleton } from '../../../components/ui/skeleton'
import { Stat } from '../../../components/ui/stat'
import { LiveStatus } from '../../../components/ui/status-dot'
import { focusRing } from '../../../components/ui/styles'
import { allowanceCents, costCents, formatCents } from '../../../lib/money'
import type { EventItem } from '../../events/api'
import { useInbox } from '../../help/api'
import { sectionHref, useChosenEvent } from '../layout/console-event'
import { relativeTime } from '../layout/_time'
import { SectionError } from '../layout/_states'
import { useEventAlerts } from '../panels/alerts'
import { ActivityFeed } from './_audit-log-view'
import { EventWindow } from './_event-actions'
import {
  aiSpend,
  byUrgency,
  overviewErrorMessage,
  STAGE_LABELS,
  STAGE_STATUS,
  useTeamOverview,
  type EventOverview,
} from './_team-overview-api'
import { AttentionChips } from './_team-overview-view'

/**
 * Console section "Overview" (C-03): how the chosen event is going at a glance. The AI access
 * window, five KPIs that each open their section (teams, waiting for approval, open help, AI
 * spend against the caps, alerts), the teams that need attention with their reasons, and the
 * latest changes from the audit log.
 */
export function OverviewSection() {
  const event = useChosenEvent()
  const overview = useTeamOverview(event.id)
  return (
    <div className="grid min-w-0 gap-section">
      <div className="grid gap-4">
        <EventWindow event={event} />
        <Kpis event={event} overview={overview.data} overviewFailed={overview.isError} />
      </div>
      <div className="grid min-w-0 gap-section lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] lg:gap-8">
        {overview.isError ? (
          <SectionError title="We couldn’t load the teams" onRetry={() => void overview.refetch()}>
            {overviewErrorMessage(overview.error)}
          </SectionError>
        ) : (
          <Attention event={event} overview={overview.data} />
        )}
        <Panel
          title="Recent activity"
          link={{ to: sectionHref('audit', event.id), label: 'Open the audit log' }}
        >
          <ActivityFeed
            query={{ event_id: event.id, limit: 8 }}
            timeZone={event.timezone}
            label="Recent activity"
            empty="Nothing has happened at this event yet."
            details={false}
          />
        </Panel>
      </div>
    </div>
  )
}

/** A KPI card that opens its section. */
function KpiLink({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link
      to={to}
      className={cn(
        'block rounded-lg transition-colors [&>[data-slot=stat]]:h-full [&>[data-slot=stat]]:hover:border-border-strong',
        focusRing,
      )}
    >
      {children}
    </Link>
  )
}

function Kpis({
  event,
  overview,
  overviewFailed,
}: {
  event: EventItem
  overview?: EventOverview
  overviewFailed: boolean
}) {
  const inbox = useInbox(event.id, 'all')
  const alerts = useEventAlerts(event.id)
  // Inside the Stat's number (a <p>): a span-shaped skeleton.
  const loading = (
    <span aria-hidden="true" className="inline-block h-8 w-14 animate-pulse rounded-md bg-muted" />
  )

  const openHelp = inbox.data
    ? (inbox.data.counts.open ?? 0) + (inbox.data.counts.in_progress ?? 0)
    : undefined
  const oldestOpen = inbox.data?.requests
    .filter((r) => r.status !== 'resolved')
    .map((r) => r.created_at)
    .sort()[0]
  const spend = overview ? aiSpend(overview.teams) : undefined
  const activeAlerts = alerts.data
    ? alerts.data.alerts.filter((a) => a.active).length +
      alerts.data.token_flags.filter((f) => f.active).length
    : undefined
  const waiting = overview?.counts.by_stage.awaiting_approval ?? 0

  return (
    <ul aria-label="Key numbers" className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-5">
      <li>
        <KpiLink to={sectionHref('teams', event.id)}>
          <Stat
            icon={<UsersIcon />}
            label="Teams"
            value={overview ? overview.counts.teams : overviewFailed ? '—' : loading}
            hint={
              overview
                ? overview.counts.needs_attention === 0
                  ? 'All on track'
                  : `${String(overview.counts.needs_attention)} need attention`
                : undefined
            }
          />
        </KpiLink>
      </li>
      <li>
        <KpiLink to={sectionHref('teams', event.id)}>
          <Stat
            icon={<UserPlusIcon />}
            label="To approve"
            value={overview ? waiting : overviewFailed ? '—' : loading}
            hint={overview ? (waiting === 0 ? 'Nothing waiting' : 'Waiting for you') : undefined}
          />
        </KpiLink>
      </li>
      <li>
        <KpiLink to={sectionHref('help', event.id)}>
          <Stat
            icon={<LifeBuoyIcon />}
            label="Open help"
            value={openHelp ?? (inbox.isError ? '—' : loading)}
            hint={
              openHelp === undefined
                ? undefined
                : oldestOpen
                  ? `Oldest asked ${relativeTime(oldestOpen)}`
                  : 'Nobody is waiting'
            }
          />
        </KpiLink>
      </li>
      <li>
        <KpiLink to={sectionHref('spend', event.id)}>
          <Stat
            icon={<CoinsIcon />}
            label="AI spend"
            value={
              spend
                ? formatCents(costCents(spend.used), { whole: spend.used >= 100 })
                : overviewFailed
                  ? '—'
                  : loading
            }
            hint={
              spend
                ? spend.cap > 0
                  ? `${String(Math.round((spend.used / spend.cap) * 100))}% of ${formatCents(allowanceCents(spend.cap), { whole: true })} in caps`
                  : 'No team has AI yet'
                : undefined
            }
          />
        </KpiLink>
      </li>
      <li className="col-span-2 md:col-span-1">
        <KpiLink to={sectionHref('alerts', event.id)}>
          <Stat
            icon={<BellRingIcon />}
            label="Alerts"
            value={activeAlerts ?? (alerts.isError ? '—' : loading)}
            hint={
              activeAlerts === undefined
                ? undefined
                : activeAlerts === 0
                  ? 'Nothing happening'
                  : 'Still happening'
            }
          />
        </KpiLink>
      </li>
    </ul>
  )
}

function Panel({
  title,
  link,
  children,
}: {
  title: string
  link?: { to: string; label: string }
  children: ReactNode
}) {
  const id = useId()
  return (
    <section aria-labelledby={id} className="grid min-w-0 content-start gap-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id={id} className="type-h3">
          {title}
        </h2>
        {link && (
          <Link
            to={link.to}
            className={cn('text-sm text-link underline-offset-4 hover:underline', focusRing)}
          >
            {link.label}
          </Link>
        )}
      </div>
      {children}
    </section>
  )
}

/** The teams that need attention, most urgent first, each with its reasons. */
function Attention({ event, overview }: { event: EventItem; overview?: EventOverview }) {
  const teams = overview ? byUrgency(overview.teams.filter((t) => t.needs_attention)) : []
  const shown = teams.slice(0, 6)
  return (
    <Panel
      title="Needs attention"
      link={{ to: sectionHref('teams', event.id), label: 'See every team' }}
    >
      {!overview ? (
        <div className="grid gap-2" aria-busy="true">
          <p role="status" className="sr-only">
            Loading the teams…
          </p>
          {Array.from({ length: 4 }, (_, i) => (
            <Skeleton key={i} className="h-16 rounded-lg" />
          ))}
        </div>
      ) : overview.counts.teams === 0 ? (
        <p className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">
          No teams have registered yet.
        </p>
      ) : teams.length === 0 ? (
        <p className="flex items-center gap-2 rounded-lg border bg-card p-4 text-sm">
          <CircleCheckIcon aria-hidden="true" className="size-5 text-success-subtle-foreground" />
          {onTrackWords(overview.teams.filter((t) => t.stage !== 'rejected').length)}
        </p>
      ) : (
        <ul className="grid divide-y overflow-hidden rounded-lg border bg-card">
          {shown.map((t) => (
            <li key={t.team_id}>
              <Link
                to={sectionHref('teams', event.id, { team: t.team_id })}
                className={cn(
                  'grid gap-2 px-4 py-3 transition-colors hover:bg-hover sm:grid-cols-[minmax(0,11rem)_minmax(0,1fr)] sm:items-center',
                  focusRing,
                  'focus-visible:ring-inset focus-visible:ring-offset-0',
                )}
              >
                <span className="grid min-w-0 gap-1">
                  <span className="truncate font-medium text-foreground">{t.team_name}</span>
                  <LiveStatus status={STAGE_STATUS[t.stage]}>{STAGE_LABELS[t.stage]}</LiveStatus>
                </span>
                <AttentionChips team={t} max={3} />
              </Link>
            </li>
          ))}
          {teams.length > shown.length && (
            <li className="px-4 py-2.5 text-sm text-muted-foreground">
              and {teams.length - shown.length} more
            </li>
          )}
        </ul>
      )}
    </Panel>
  )
}

/** "All 4 teams are on track.", counting only the teams taking part (not rejected, #39). */
function onTrackWords(taking: number): string {
  if (taking === 0) return 'No team is taking part yet.'
  return taking === 1
    ? 'The 1 team taking part is on track.'
    : `All ${String(taking)} teams are on track.`
}
