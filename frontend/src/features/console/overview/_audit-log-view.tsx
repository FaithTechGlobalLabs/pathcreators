import { ScrollTextIcon } from 'lucide-react'
import { useId, useState, type ReactNode } from 'react'

import { cn } from '../../../components/cn'
import { Button } from '../../../components/ui/button'
import { EmptyState } from '../../../components/ui/empty-state'
import { Input } from '../../../components/ui/input'
import { Label } from '../../../components/ui/label'
import { focusRing, inputClasses } from '../../../components/ui/styles'
import {
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '../../../components/ui/table'
import type { EventItem } from '../../events/api'
import { wallTimeToInstant } from '../../events/timezone'
import { useConsoleEvent } from '../layout/console-event'
import {
  actionLabel,
  actorName,
  auditErrorMessage,
  detailItems,
  PAGE_SIZE,
  SCOPE_LABELS,
  useAuditFacets,
  useAuditPage,
  type AuditEntry,
  type AuditQuery,
} from './_audit-log-api'
import { useTeamOverview } from './_team-overview-api'

/** The browser's own zone, for "every event" (no single event's zone applies). */
function localZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone
}

function when(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat('en-GB', {
    timeZone,
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).format(new Date(iso))
}

/**
 * The console's audit log viewer (E12.S2, OPS-03, NFR-12): who did what, when and to what, for
 * the events you manage. Filter by event, team, who acted, action and time range; newest
 * first, a page at a time.
 */
export function AuditLogSection() {
  const { status, event, events } = useConsoleEvent()
  if (status === 'loading') {
    return (
      <p role="status" className="text-muted-foreground">
        Loading your events…
      </p>
    )
  }
  if (status === 'error' || !event) {
    return (
      <p className="text-muted-foreground">The audit log shows here once you manage an event.</p>
    )
  }
  return <AuditLogViewer key={event.id} initialEvent={event} events={events} />
}

interface Filters {
  eventId: string
  teamId: string
  actor: string
  action: string
  from: string
  to: string
}

function AuditLogViewer({
  initialEvent,
  events,
}: {
  initialEvent: EventItem
  events: EventItem[]
}) {
  const [filters, setFilters] = useState<Filters>({
    eventId: initialEvent.id,
    teamId: '',
    actor: '',
    action: '',
    from: '',
    to: '',
  })
  const [cursors, setCursors] = useState<number[]>([])
  const event = events.find((e) => e.id === filters.eventId)
  const zone = event?.timezone ?? localZone()
  const range = rangeOf(filters, zone)
  const query: AuditQuery = {
    event_id: filters.eventId || undefined,
    team_id: filters.teamId || undefined,
    actor: filters.actor || undefined,
    action: filters.action || undefined,
    since: range.since,
    until: range.until,
    before: cursors.at(-1),
    limit: PAGE_SIZE,
  }
  const page = useAuditPage(query, !range.problem)
  const change = (next: Partial<Filters>) => {
    setFilters((current) => ({
      ...current,
      ...next,
      // A team belongs to one event.
      ...(next.eventId !== undefined && next.eventId !== current.eventId ? { teamId: '' } : {}),
    }))
    setCursors([])
  }

  return (
    <div className="space-y-4">
      <p className="text-muted-foreground">
        Every change people and PathCreators made, newest first. Times are in{' '}
        {event ? `${event.name}'s time zone (${zone})` : `your time zone (${zone})`}.
      </p>
      <AuditFilters
        filters={filters}
        events={events}
        zone={zone}
        rangeProblem={range.problem}
        onChange={change}
      />
      {page.isError ? (
        <div className="space-y-2">
          <p role="alert">{auditErrorMessage(page.error)}</p>
          <Button variant="outline" size="sm" onClick={() => void page.refetch()}>
            Try again
          </Button>
        </div>
      ) : !page.data ? (
        <p role="status" className="text-muted-foreground">
          {range.problem ? 'Fix the time range to see entries.' : 'Loading the audit log…'}
        </p>
      ) : page.data.entries.length === 0 ? (
        <EmptyState
          icon={<ScrollTextIcon />}
          title="Nothing found"
          description={
            cursors.length > 0
              ? 'There are no older entries.'
              : 'No entries match these filters. Try a wider time range or fewer filters.'
          }
        />
      ) : (
        <>
          <AuditTable entries={page.data.entries} timeZone={zone} caption="Audit log entries" />
          <nav aria-label="Audit log pages" className="flex flex-wrap items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={cursors.length === 0}
              onClick={() => {
                setCursors(cursors.slice(0, -1))
              }}
            >
              Newer entries
            </Button>
            <span className="text-sm text-muted-foreground">Page {cursors.length + 1}</span>
            <Button
              variant="outline"
              size="sm"
              disabled={page.data.next_before === null || page.isPlaceholderData}
              onClick={() => {
                if (page.data.next_before !== null) {
                  setCursors([...cursors, page.data.next_before])
                }
              }}
            >
              Older entries
            </Button>
          </nav>
        </>
      )}
    </div>
  )
}

function rangeOf(
  filters: Filters,
  zone: string,
): { since?: string; until?: string; problem?: string } {
  const instant = (value: string) => (value ? wallTimeToInstant(value, zone) : undefined)
  const since = instant(filters.from)
  const until = instant(filters.to)
  if (since !== undefined && Number.isNaN(since)) return { problem: 'Give a full date and time.' }
  if (until !== undefined && Number.isNaN(until)) return { problem: 'Give a full date and time.' }
  if (since !== undefined && until !== undefined && until <= since) {
    return { problem: 'The end must be after the start.' }
  }
  return {
    since: since === undefined ? undefined : new Date(since).toISOString(),
    until: until === undefined ? undefined : new Date(until).toISOString(),
  }
}

function Field({ id, label, children }: { id: string; label: string; children: ReactNode }) {
  return (
    <div className="grid gap-2">
      <Label htmlFor={id}>{label}</Label>
      {children}
    </div>
  )
}

function AuditFilters({
  filters,
  events,
  zone,
  rangeProblem,
  onChange,
}: {
  filters: Filters
  events: EventItem[]
  zone: string
  rangeProblem?: string
  onChange: (next: Partial<Filters>) => void
}) {
  const ids = {
    event: useId(),
    team: useId(),
    actor: useId(),
    action: useId(),
    from: useId(),
    to: useId(),
    problem: useId(),
  }
  const teams = useTeamOverview(filters.eventId, filters.eventId !== '')
  const facets = useAuditFacets(filters.eventId)
  const select = `${inputClasses} h-10`
  return (
    <fieldset className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
      <legend className="sr-only">Filter the audit log</legend>
      <Field id={ids.event} label="Event">
        <select
          id={ids.event}
          className={select}
          value={filters.eventId}
          onChange={(e) => {
            onChange({ eventId: e.target.value })
          }}
        >
          {(events.length > 1 || facets.data?.scope === 'everything') && (
            <option value="">{SCOPE_LABELS[facets.data?.scope ?? 'some_events']}</option>
          )}
          {events.map((e) => (
            <option key={e.id} value={e.id}>
              {e.name}
            </option>
          ))}
        </select>
      </Field>
      <Field id={ids.team} label="Team">
        <select
          id={ids.team}
          className={select}
          value={filters.teamId}
          disabled={!filters.eventId}
          onChange={(e) => {
            onChange({ teamId: e.target.value })
          }}
        >
          <option value="">{filters.eventId ? 'Every team' : 'Pick an event first'}</option>
          {(teams.data?.teams ?? [])
            .map((t) => ({ id: t.team_id, name: t.team_name }))
            .sort((a, b) => a.name.localeCompare(b.name))
            .map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
        </select>
      </Field>
      <Field id={ids.actor} label="Who">
        <select
          id={ids.actor}
          className={select}
          value={filters.actor}
          onChange={(e) => {
            onChange({ actor: e.target.value })
          }}
        >
          <option value="">Anyone</option>
          {(facets.data?.actors ?? []).map((a) => (
            <option key={a.key} value={a.key}>
              {actorName(a)}
            </option>
          ))}
        </select>
      </Field>
      <Field id={ids.action} label="What">
        <select
          id={ids.action}
          className={select}
          value={filters.action}
          onChange={(e) => {
            onChange({ action: e.target.value })
          }}
        >
          <option value="">Any action</option>
          {(facets.data?.actions ?? []).map((a) => (
            <option key={a} value={a}>
              {actionLabel(a)}
            </option>
          ))}
        </select>
      </Field>
      <Field id={ids.from} label={`From (${zone})`}>
        <Input
          id={ids.from}
          type="datetime-local"
          value={filters.from}
          aria-describedby={rangeProblem ? ids.problem : undefined}
          aria-invalid={rangeProblem ? true : undefined}
          max={filters.to || undefined}
          onChange={(e) => {
            onChange({ from: e.target.value })
          }}
        />
      </Field>
      <Field id={ids.to} label={`Until (${zone})`}>
        <Input
          id={ids.to}
          type="datetime-local"
          value={filters.to}
          aria-describedby={rangeProblem ? ids.problem : undefined}
          aria-invalid={rangeProblem ? true : undefined}
          min={filters.from || undefined}
          onChange={(e) => {
            onChange({ to: e.target.value })
          }}
        />
      </Field>
      {rangeProblem && (
        <p id={ids.problem} className="text-sm font-medium text-destructive sm:col-span-2">
          {rangeProblem}
        </p>
      )}
      {(filters.teamId || filters.actor || filters.action || filters.from || filters.to) && (
        <div className="sm:col-span-2 lg:col-span-3">
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              onChange({ teamId: '', actor: '', action: '', from: '', to: '' })
            }}
          >
            Clear filters
          </Button>
        </div>
      )}
    </fieldset>
  )
}

/** Entries in a table that scrolls sideways on its own on small screens. */
export function AuditTable({
  entries,
  timeZone,
  caption,
  showTeam = true,
}: {
  entries: AuditEntry[]
  timeZone: string
  caption: string
  showTeam?: boolean
}) {
  const headingId = useId()
  return (
    <div
      role="region"
      aria-labelledby={headingId}
      tabIndex={0}
      className={cn('relative w-full overflow-x-auto rounded-md border', focusRing)}
    >
      <table aria-labelledby={headingId} className="w-full text-sm">
        <caption id={headingId} className="sr-only">
          {caption}
        </caption>
        <TableHeader>
          <TableRow className="hover:bg-transparent">
            <TableHead>When</TableHead>
            <TableHead>Who</TableHead>
            <TableHead>What</TableHead>
            {showTeam && <TableHead>Team</TableHead>}
            <TableHead>About</TableHead>
            <TableHead>Details</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {entries.map((e) => (
            <TableRow key={e.seq} className="align-top">
              <TableCell className="whitespace-nowrap">
                <time dateTime={e.at}>{when(e.at, timeZone)}</time>
              </TableCell>
              <TableCell>
                {e.actor.deleted ? (
                  <span className="text-muted-foreground italic">Deleted account</span>
                ) : (
                  actorName(e.actor)
                )}
              </TableCell>
              <TableCell>
                {actionLabel(e.action)}
                <span className="block text-xs text-muted-foreground">{e.action}</span>
              </TableCell>
              {showTeam && (
                <TableCell>
                  {e.team_name ?? <span className="text-muted-foreground">—</span>}
                  {e.event_name && (
                    <span className="block text-xs text-muted-foreground">{e.event_name}</span>
                  )}
                </TableCell>
              )}
              <TableCell>
                <Target entry={e} />
              </TableCell>
              <TableCell className="min-w-48">
                <Details entry={e} />
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </table>
    </div>
  )
}

const TARGET_WORDS: Record<string, string> = {
  user: 'Person',
  team: 'Team',
  team_quota: 'AI quota',
  team_repository: 'Repository',
  team_environment: 'Team space',
  event: 'Event',
  team_invite: 'Invitation',
}

function Target({ entry }: { entry: AuditEntry }) {
  const kind = TARGET_WORDS[entry.target_type] ?? entry.target_type
  if (entry.target_name) {
    return (
      <>
        {entry.target_deleted ? (
          <span className="text-muted-foreground italic">Deleted account</span>
        ) : (
          entry.target_name
        )}
        <span className="block text-xs text-muted-foreground">{kind}</span>
      </>
    )
  }
  return <span>{kind}</span>
}

function Details({ entry }: { entry: AuditEntry }) {
  const items = detailItems(entry.details, entry.people)
  if (items.length === 0) return <span className="text-muted-foreground">—</span>
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-2 gap-y-0.5 text-xs">
      {items.map((item) => (
        <div key={item.label} className="contents">
          <dt className="text-muted-foreground">{item.label}</dt>
          <dd className="break-words">{item.value}</dd>
        </div>
      ))}
    </dl>
  )
}

/** The latest entries about one team, for its detail view. */
export function TeamActivity({
  eventId,
  teamId,
  teamName,
  timeZone,
}: {
  eventId: string
  teamId: string
  teamName: string
  timeZone: string
}) {
  const page = useAuditPage({ event_id: eventId, team_id: teamId, limit: 10 })
  if (page.isError) return <p role="alert">{auditErrorMessage(page.error)}</p>
  if (!page.data) {
    return (
      <p role="status" className="text-sm text-muted-foreground">
        Loading recent activity…
      </p>
    )
  }
  if (page.data.entries.length === 0) {
    return <p className="text-sm text-muted-foreground">Nothing has happened to {teamName} yet.</p>
  }
  return (
    <AuditTable
      entries={page.data.entries}
      timeZone={timeZone}
      caption={`Recent activity for ${teamName}`}
      showTeam={false}
    />
  )
}
