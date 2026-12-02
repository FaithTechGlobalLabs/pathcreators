import { BotIcon, ChevronDownIcon, ListFilterIcon, ScrollTextIcon } from 'lucide-react'
import { useId, useState, type ReactNode } from 'react'

import { cn } from '../../../components/cn'
import { Avatar } from '../../../components/ui/avatar'
import { Badge } from '../../../components/ui/badge'
import { Button } from '../../../components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from '../../../components/ui/dropdown-menu'
import { EmptyState } from '../../../components/ui/empty-state'
import { FilterChips, type FilterChip } from '../../../components/ui/filter-chips'
import { FormField } from '../../../components/ui/form-field'
import { Input } from '../../../components/ui/input'
import { SegmentedControl } from '../../../components/ui/segmented-control'
import { SkeletonText } from '../../../components/ui/skeleton'
import { focusRing } from '../../../components/ui/styles'
import type { EventItem } from '../../events/api'
import { wallTimeToInstant } from '../../events/timezone'
import { useChosenEvent, useConsoleEvent } from '../layout/console-event'
import { RelativeTime } from '../layout/_relative-time'
import { SectionError, SectionSkeleton } from '../layout/_states'
import { dayKey, dayLabel } from '../layout/_time'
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

type When = 'any' | 'hour' | 'day' | 'week' | 'custom'

const WHEN_LABELS: Record<When, string> = {
  any: 'Any time',
  hour: 'Last hour',
  day: 'Last 24 hours',
  week: 'Last 7 days',
  custom: 'Between two times',
}

const WHEN_MS: Partial<Record<When, number>> = {
  hour: 60 * 60_000,
  day: 24 * 60 * 60_000,
  week: 7 * 24 * 60 * 60_000,
}

interface Filters {
  /** '' for every event the reader may see (admins: platform-wide changes too). */
  eventId: string
  teamId: string
  actor: string
  action: string
  when: When
  from: string
  to: string
}

/**
 * The console's audit log (E12.S2, OPS-03, NFR-12; C-07): who did what, when and to what, as a
 * timeline grouped by day, in plain sentences with the person's avatar, relative times (exact on
 * hover) and changes as "before → after". Filter by team, who, what and when; the filters in
 * force show as chips. Details stay one click away ("View details"), never raw data.
 */
export function AuditLogSection() {
  const event = useChosenEvent()
  const { events } = useConsoleEvent()
  return <AuditLogViewer initialEvent={event} events={events} />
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
    when: 'any',
    from: '',
    to: '',
  })
  // The `before` cursor of each page shown so far; the first page has none.
  const [cursors, setCursors] = useState<(number | undefined)[]>([undefined])
  // "Last hour" counts from when it was picked, so the query stays the same while you read.
  const [pickedAt, setPickedAt] = useState(() => Date.now())
  const event = events.find((e) => e.id === filters.eventId)
  const zone = event?.timezone ?? localZone()
  const range = rangeOf(filters, zone, pickedAt)
  const base: AuditQuery = {
    event_id: filters.eventId || undefined,
    team_id: filters.teamId || undefined,
    actor: filters.actor || undefined,
    action: filters.action || undefined,
    since: range.since,
    until: range.until,
    limit: PAGE_SIZE,
  }
  const change = (next: Partial<Filters>) => {
    setFilters((current) => ({
      ...current,
      ...next,
      // A team belongs to one event.
      ...(next.eventId !== undefined && next.eventId !== current.eventId ? { teamId: '' } : {}),
    }))
    if (next.when) setPickedAt(Date.now())
    setCursors([undefined])
  }

  return (
    <div className="grid max-w-4xl min-w-0 gap-5">
      <AuditFilters
        filters={filters}
        events={events}
        zone={zone}
        rangeProblem={range.problem}
        onChange={change}
      />
      <p className="text-sm text-muted-foreground">
        Times are in {event ? `${event.name}'s time zone (${zone})` : `your time zone (${zone})`}.
        Hover a time for the exact moment.
      </p>
      {range.problem ? (
        <p className="text-sm text-muted-foreground">Fix the time range to see entries.</p>
      ) : (
        <AuditPages
          base={base}
          cursors={cursors}
          zone={zone}
          showEvent={!filters.eventId}
          onMore={(before) => {
            setCursors([...cursors, before])
          }}
        />
      )}
    </div>
  )
}

/** Every page loaded so far, one after another, then "Load older entries". */
function AuditPages({
  base,
  cursors,
  zone,
  showEvent,
  onMore,
}: {
  base: AuditQuery
  cursors: (number | undefined)[]
  zone: string
  showEvent: boolean
  onMore: (before: number) => void
}) {
  return (
    <div className="grid gap-6">
      {cursors.map((before, i) => (
        <AuditPage
          key={before ?? 'first'}
          query={{ ...base, before }}
          zone={zone}
          first={i === 0}
          last={i === cursors.length - 1}
          showEvent={showEvent}
          onMore={onMore}
        />
      ))}
    </div>
  )
}

function AuditPage({
  query,
  zone,
  first,
  last,
  showEvent,
  onMore,
}: {
  query: AuditQuery
  zone: string
  first: boolean
  last: boolean
  showEvent: boolean
  onMore: (before: number) => void
}) {
  const page = useAuditPage(query)
  if (page.isError) {
    return (
      <SectionError title="We couldn’t load the audit log" onRetry={() => void page.refetch()}>
        {auditErrorMessage(page.error)}
      </SectionError>
    )
  }
  if (!page.data) return <SectionSkeleton label="Loading the audit log" rows={6} />
  const { entries, next_before: nextBefore } = page.data
  if (entries.length === 0) {
    return first ? (
      <EmptyState
        icon={<ScrollTextIcon />}
        headingLevel={2}
        title="Nothing found"
        description="No entries match these filters. Try a wider time range or fewer filters."
      />
    ) : (
      <p className="text-sm text-muted-foreground">There are no older entries.</p>
    )
  }
  return (
    <>
      <AuditTimeline entries={entries} timeZone={zone} showEvent={showEvent} />
      {last && (
        <div className="flex items-center gap-3">
          {nextBefore !== null ? (
            <Button
              variant="outline"
              disabled={page.isPlaceholderData}
              onClick={() => {
                onMore(nextBefore)
              }}
            >
              Load older entries
            </Button>
          ) : (
            <p className="text-sm text-muted-foreground">That’s everything.</p>
          )}
        </div>
      )}
    </>
  )
}

function rangeOf(
  filters: Filters,
  zone: string,
  now: number,
): { since?: string; until?: string; problem?: string } {
  const span = WHEN_MS[filters.when]
  if (span) return { since: new Date(now - span).toISOString() }
  if (filters.when !== 'custom') return {}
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

/** A compact filter: a button naming the filter and its value, opening a menu of choices. */
function FilterMenu({
  label,
  value,
  options,
  onChange,
  disabled = false,
}: {
  label: string
  value: string
  options: { value: string; label: string }[]
  onChange: (value: string) => void
  disabled?: boolean
}) {
  const current = options.find((o) => o.value === value)
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" size="sm" className="h-10 sm:h-9" disabled={disabled}>
          {label}
          {value && current && (
            <span className="max-w-40 truncate text-muted-foreground">: {current.label}</span>
          )}
          <ChevronDownIcon aria-hidden="true" className="text-muted-foreground" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="max-h-80 w-64 overflow-y-auto">
        <DropdownMenuLabel>{label}</DropdownMenuLabel>
        <DropdownMenuRadioGroup value={value} onValueChange={onChange}>
          {options.map((o) => (
            <DropdownMenuRadioItem key={o.value || 'any'} value={o.value}>
              {o.label}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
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
  const problemId = useId()
  const chosenEvent = useChosenEvent()
  const teams = useTeamOverview(filters.eventId, filters.eventId !== '')
  const facets = useAuditFacets(filters.eventId)
  const teamOptions = [
    { value: '', label: 'Every team' },
    ...(teams.data?.teams ?? [])
      .map((t) => ({ value: t.team_id, label: t.team_name }))
      .sort((a, b) => a.label.localeCompare(b.label)),
  ]
  const actorOptions = [
    { value: '', label: 'Anyone' },
    ...(facets.data?.actors ?? []).map((a) => ({ value: a.key, label: actorName(a) })),
  ]
  const actionOptions = [
    { value: '', label: 'Any action' },
    ...(facets.data?.actions ?? []).map((a) => ({ value: a, label: actionLabel(a) })),
  ]
  const canWiden = events.length > 1 || facets.data?.scope === 'everything'
  const nameOf = (options: { value: string; label: string }[], value: string) =>
    options.find((o) => o.value === value)?.label ?? value

  const chips: FilterChip[] = [
    ...(filters.teamId
      ? [{ id: 'teamId', label: 'Team', value: nameOf(teamOptions, filters.teamId) }]
      : []),
    ...(filters.actor
      ? [{ id: 'actor', label: 'Who', value: nameOf(actorOptions, filters.actor) }]
      : []),
    ...(filters.action
      ? [{ id: 'action', label: 'What', value: nameOf(actionOptions, filters.action) }]
      : []),
    ...(filters.when !== 'any'
      ? [{ id: 'when', label: 'When', value: WHEN_LABELS[filters.when] }]
      : []),
  ]

  return (
    <div role="group" aria-label="Filter the audit log" className="grid gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <ListFilterIcon aria-hidden="true" className="size-4 text-muted-foreground" />
        {canWiden && (
          <SegmentedControl
            label="Events"
            value={filters.eventId ? 'event' : 'all'}
            onValueChange={(value) => {
              onChange({ eventId: value === 'event' ? chosenEvent.id : '' })
            }}
            options={[
              { value: 'event', label: 'This event' },
              { value: 'all', label: SCOPE_LABELS[facets.data?.scope ?? 'some_events'] },
            ]}
          />
        )}
        <FilterMenu
          label="Team"
          value={filters.teamId}
          options={teamOptions}
          disabled={!filters.eventId}
          onChange={(teamId) => {
            onChange({ teamId })
          }}
        />
        <FilterMenu
          label="Who"
          value={filters.actor}
          options={actorOptions}
          onChange={(actor) => {
            onChange({ actor })
          }}
        />
        <FilterMenu
          label="What"
          value={filters.action}
          options={actionOptions}
          onChange={(action) => {
            onChange({ action })
          }}
        />
        <FilterMenu
          label="When"
          value={filters.when === 'any' ? '' : filters.when}
          options={(Object.keys(WHEN_LABELS) as When[]).map((w) => ({
            value: w === 'any' ? '' : w,
            label: WHEN_LABELS[w],
          }))}
          onChange={(value) => {
            onChange({ when: (value || 'any') as When })
          }}
        />
      </div>
      {filters.when === 'custom' && (
        <fieldset className="grid gap-3 sm:grid-cols-2 lg:max-w-2xl">
          <legend className="sr-only">Time range</legend>
          <FormField label={`From (${zone})`}>
            <Input
              type="datetime-local"
              value={filters.from}
              aria-describedby={rangeProblem ? problemId : undefined}
              aria-invalid={rangeProblem ? true : undefined}
              max={filters.to || undefined}
              onChange={(e) => {
                onChange({ from: e.target.value })
              }}
            />
          </FormField>
          <FormField label={`Until (${zone})`}>
            <Input
              type="datetime-local"
              value={filters.to}
              aria-describedby={rangeProblem ? problemId : undefined}
              aria-invalid={rangeProblem ? true : undefined}
              min={filters.from || undefined}
              onChange={(e) => {
                onChange({ to: e.target.value })
              }}
            />
          </FormField>
          {rangeProblem && (
            <p id={problemId} className="text-sm font-medium text-destructive sm:col-span-2">
              {rangeProblem}
            </p>
          )}
        </fieldset>
      )}
      <FilterChips
        filters={chips}
        onRemove={(id) => {
          onChange(id === 'when' ? { when: 'any', from: '', to: '' } : { [id]: '' })
        }}
        onClearAll={() => {
          onChange({ teamId: '', actor: '', action: '', when: 'any', from: '', to: '' })
        }}
      />
    </div>
  )
}

const TARGET_WORDS: Record<string, string> = {
  user: 'person',
  team: 'team',
  team_quota: 'AI quota',
  team_repository: 'repository',
  team_environment: 'team space',
  event: 'event',
  team_invite: 'invitation',
  help_request: 'help request',
}

function lowerFirst(text: string): string {
  return text.charAt(0).toLowerCase() + text.slice(1)
}

/** "Sam Organiser changed the AI quota for Lamplight." */
function Sentence({ entry, showTeam }: { entry: AuditEntry; showTeam: boolean }) {
  const actor = entry.actor.deleted ? (
    <span className="italic">Deleted account</span>
  ) : (
    <span className="font-semibold">{actorName(entry.actor)}</span>
  )
  const target =
    entry.target_name &&
    entry.target_name !== entry.team_name &&
    !(entry.target_type === 'user' && entry.target_id === entry.actor.user_id) ? (
      entry.target_deleted ? (
        <span className="italic">Deleted account</span>
      ) : (
        <span className="font-medium">{entry.target_name}</span>
      )
    ) : null
  return (
    <span className="font-normal">
      {actor} {lowerFirst(actionLabel(entry.action))}
      {target && <>: {target}</>}
      {showTeam && entry.team_name && (
        <>
          {' '}
          <span className="text-muted-foreground">in</span>{' '}
          <span className="font-medium">{entry.team_name}</span>
        </>
      )}
    </span>
  )
}

/** Changes as "Budget $30.00 → $45.00" chips; everything else behind "View details". */
function EntryDetails({ entry, timeZone }: { entry: AuditEntry; timeZone: string }) {
  const [open, setOpen] = useState(false)
  const id = useId()
  const items = detailItems(entry.details, entry.people, timeZone)
  const changes = items.filter((i) => i.value.includes(' → '))
  const kind = TARGET_WORDS[entry.target_type]
  if (items.length === 0 && !kind) return null
  return (
    <div className="grid gap-2">
      {changes.length > 0 && (
        <ul className="flex flex-wrap gap-1.5" aria-label="Changes">
          {changes.map((c) => (
            <li key={c.label}>
              <Badge variant="neutral" shape="tag" className="font-normal whitespace-normal">
                <span className="text-muted-foreground">{c.label}</span>
                <span className="text-foreground">{c.value}</span>
              </Badge>
            </li>
          ))}
        </ul>
      )}
      {items.length > 0 && (
        <div>
          <button
            type="button"
            aria-expanded={open}
            aria-controls={id}
            onClick={() => {
              setOpen(!open)
            }}
            className={cn(
              'inline-flex cursor-pointer items-center gap-1 rounded-sm text-xs font-medium text-muted-foreground hover:text-foreground',
              focusRing,
            )}
          >
            <ChevronDownIcon
              aria-hidden="true"
              className={cn('size-3.5 transition-transform', open && 'rotate-180')}
            />
            {open ? 'Hide details' : 'View details'}
          </button>
          <dl
            id={id}
            hidden={!open}
            className="mt-2 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 rounded-md border bg-subtle p-3 text-xs"
          >
            {items.map((item) => (
              <div key={item.label} className="contents">
                <dt className="text-muted-foreground">{item.label}</dt>
                <dd className="break-words text-foreground">{item.value}</dd>
              </div>
            ))}
            {kind && (
              <div className="contents">
                <dt className="text-muted-foreground">About</dt>
                <dd className="text-foreground">{kind}</dd>
              </div>
            )}
          </dl>
        </div>
      )}
    </div>
  )
}

function ActorMark({ entry }: { entry: AuditEntry }) {
  if (entry.actor.type === 'system') {
    return (
      <span className="flex size-7 items-center justify-center rounded-full border bg-surface-raised text-muted-foreground">
        <BotIcon aria-hidden="true" className="size-3.5" />
      </span>
    )
  }
  return <Avatar name={entry.actor.deleted ? '?' : entry.actor.name} size="xs" className="m-0.5" />
}

/** One entry of the timeline. */
function EntryItem({
  entry,
  timeZone,
  showTeam,
  showEvent,
  line,
  details = true,
}: {
  entry: AuditEntry
  timeZone: string
  showTeam: boolean
  showEvent: boolean
  line: boolean
  details?: boolean
}) {
  return (
    <li className="relative grid grid-cols-[1.75rem_minmax(0,1fr)] gap-x-3 pb-5 last:pb-0">
      {line && (
        <span aria-hidden="true" className="absolute top-8 bottom-1 left-3.5 w-px bg-border" />
      )}
      <span aria-hidden="true" className="relative">
        <ActorMark entry={entry} />
      </span>
      <div className="grid min-w-0 gap-1.5 pt-1">
        <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
          <p className="min-w-0 text-sm text-foreground">
            <Sentence entry={entry} showTeam={showTeam} />
          </p>
          <RelativeTime
            iso={entry.at}
            timeZone={timeZone}
            className="text-xs whitespace-nowrap text-muted-foreground tabular-nums"
          />
        </div>
        {showEvent && entry.event_name && (
          <p className="text-xs text-muted-foreground">{entry.event_name}</p>
        )}
        {details && <EntryDetails entry={entry} timeZone={timeZone} />}
      </div>
    </li>
  )
}

/** Entries grouped by day ("Today", "Yesterday", "Sun 10 Mar"), each day a short timeline. */
export function AuditTimeline({
  entries,
  timeZone,
  showTeam = true,
  showEvent = false,
  label = 'Audit log entries',
}: {
  entries: AuditEntry[]
  timeZone: string
  showTeam?: boolean
  showEvent?: boolean
  label?: string
}) {
  const days: { key: string; label: string; entries: AuditEntry[] }[] = []
  for (const entry of entries) {
    const key = dayKey(entry.at, timeZone)
    const day = days.at(-1)
    if (day?.key === key) day.entries.push(entry)
    else days.push({ key, label: dayLabel(entry.at, timeZone), entries: [entry] })
  }
  return (
    <div className="grid gap-6" aria-label={label} role="group">
      {days.map((day) => (
        <DaySection key={day.key} label={day.label}>
          <ol className="grid">
            {day.entries.map((entry, i) => (
              <EntryItem
                key={entry.seq}
                entry={entry}
                timeZone={timeZone}
                showTeam={showTeam}
                showEvent={showEvent}
                line={i < day.entries.length - 1}
              />
            ))}
          </ol>
        </DaySection>
      ))}
    </div>
  )
}

function DaySection({ label, children }: { label: string; children: ReactNode }) {
  const id = useId()
  return (
    <section aria-labelledby={id} className="grid gap-3">
      <h2
        id={id}
        className="sticky top-0 z-[1] bg-background/95 py-1 text-xs font-medium text-muted-foreground backdrop-blur-sm"
      >
        {label}
      </h2>
      {children}
    </section>
  )
}

/** The latest entries about one team, for its drawer: no day headings, no team names. */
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
  return (
    <ActivityFeed
      query={{ event_id: eventId, team_id: teamId, limit: 10 }}
      timeZone={timeZone}
      label={`Recent activity for ${teamName}`}
      empty={`Nothing has happened to ${teamName} yet.`}
      showTeam={false}
    />
  )
}

/** A short list of the latest entries (the overview's "Recent activity", a team's activity). */
export function ActivityFeed({
  query,
  timeZone,
  label,
  empty,
  showTeam = true,
  details = true,
}: {
  query: AuditQuery
  timeZone: string
  label: string
  empty: string
  showTeam?: boolean
  /** "View details" under each entry (off for the overview's short feed). */
  details?: boolean
}) {
  const page = useAuditPage(query)
  if (page.isError) {
    return (
      <p role="alert" className="text-sm">
        {auditErrorMessage(page.error)}
      </p>
    )
  }
  if (!page.data) {
    return (
      <div aria-busy="true">
        <p role="status" className="sr-only">
          Loading recent activity…
        </p>
        <SkeletonText lines={5} />
      </div>
    )
  }
  if (page.data.entries.length === 0) {
    return <p className="text-sm text-muted-foreground">{empty}</p>
  }
  return (
    <ol aria-label={label} className="grid">
      {page.data.entries.map((entry, i, all) => (
        <EntryItem
          key={entry.seq}
          entry={entry}
          timeZone={timeZone}
          showTeam={showTeam}
          showEvent={false}
          details={details}
          line={i < all.length - 1}
        />
      ))}
    </ol>
  )
}
