import {
  ArrowDownIcon,
  ArrowUpDownIcon,
  ArrowUpIcon,
  CheckCircle2Icon,
  UsersIcon,
} from 'lucide-react'
import { useId, useMemo, useState, type ReactNode } from 'react'
import { Link } from 'react-router'

import { cn } from '../../../components/cn'
import { Badge } from '../../../components/ui/badge'
import { Button } from '../../../components/ui/button'
import { Checkbox } from '../../../components/ui/checkbox'
import { EmptyState } from '../../../components/ui/empty-state'
import { Input } from '../../../components/ui/input'
import { Label } from '../../../components/ui/label'
import { Progress } from '../../../components/ui/progress'
import { focusRing, inputClasses } from '../../../components/ui/styles'
import {
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '../../../components/ui/table'
import type { EventItem } from '../../events/api'
import { useConsoleEvent } from '../layout/console-event'
import { ActionStatusProvider } from './_action-status-view'
import { EventActions } from './_event-actions'
import { formatWhen, plural } from './_intake-summary-api'
import { TeamRowActions } from './_team-detail'
import {
  ago,
  applyFilters,
  applySort,
  ATTENTION_LABELS,
  ATTENTION_VARIANTS,
  DEFAULT_SORT,
  limitText,
  LIMITING_LABELS,
  megabytes,
  NO_FILTERS,
  overviewErrorMessage,
  STAGE_LABELS,
  STAGES,
  usd,
  useTeamOverview,
  type EventOverview,
  type Filters,
  type Sort,
  type SortKey,
  type TeamOverview,
} from './_team-overview-api'

/** Where the overview's links lead: the console's own sections and panels for the details. */
const HOSTING_PANEL = '#panel-team-environments'
const HELP_PANEL = '#panel-help-inbox'
const INTAKE_SECTION = '#panel-intake-summary'

/**
 * The console overview (E12.S1, OPS-01): every team of the chosen event in one table, needing
 * attention first, with filters (needs attention, status, search) and sortable columns. Each
 * team links to its team page; problems link to the panel that fixes them.
 *
 * E12.S2 (OPS-02) adds the actions: event-wide ones above the table (close AI access early,
 * keep it open longer), the urgent ones on each team's row, and every one in the team's
 * "Manage" view. Each asks first, shows its status at once and refetches when the API answers.
 */
export function TeamOverviewSection() {
  const { status, event, retry } = useConsoleEvent()
  if (status === 'loading') {
    return (
      <p role="status" className="text-muted-foreground">
        Loading your events…
      </p>
    )
  }
  if (status === 'error') {
    return (
      <div className="space-y-2">
        <p role="alert">We couldn’t load your events. Try again in a minute.</p>
        <Button variant="outline" size="sm" onClick={retry}>
          Try again
        </Button>
      </div>
    )
  }
  if (!event) {
    return (
      <p className="text-muted-foreground">
        You don’t manage any events yet, so there are no teams to show. Ask a FaithTech admin if you
        think you should manage one.
      </p>
    )
  }
  return <EventTeamOverview key={event.id} event={event} />
}

function EventTeamOverview({ event }: { event: EventItem }) {
  const overview = useTeamOverview(event.id)
  if (overview.isPending) {
    return (
      <p role="status" className="text-muted-foreground">
        Loading the teams of {event.name}…
      </p>
    )
  }
  if (overview.isError) {
    return (
      <div className="space-y-2">
        <p role="alert">{overviewErrorMessage(overview.error)}</p>
        <Button variant="outline" size="sm" onClick={() => void overview.refetch()}>
          Try again
        </Button>
      </div>
    )
  }
  return (
    <ActionStatusProvider>
      <div className="space-y-4">
        <EventActions event={event} />
        <OverviewView overview={overview.data} />
      </div>
    </ActionStatusProvider>
  )
}

export function OverviewView({ overview }: { overview: EventOverview }) {
  const [filters, setFilters] = useState<Filters>(NO_FILTERS)
  const [sort, setSort] = useState<Sort>(DEFAULT_SORT)
  const shown = useMemo(
    () => applySort(applyFilters(overview.teams, filters), sort),
    [overview.teams, filters, sort],
  )
  const { counts } = overview

  if (counts.teams === 0) {
    return (
      <EmptyState
        icon={<UsersIcon />}
        title="No teams yet"
        description="When teams register for this event, you’ll see how each one is doing here."
      />
    )
  }
  return (
    <div className="space-y-4">
      <p className="text-muted-foreground">
        {counts.needs_attention === 0
          ? `All ${plural(counts.teams, 'team')} are on track.`
          : `${String(counts.needs_attention)} of ${plural(counts.teams, 'team')} need attention.`}{' '}
        {overview.window_open
          ? `AI access opened ${formatWhen(overview.window_opens_at, overview.event_timezone)}.`
          : `AI access opens ${formatWhen(overview.window_opens_at, overview.event_timezone)}.`}
      </p>
      <FilterBar overview={overview} filters={filters} onChange={setFilters} />
      <p role="status" className="text-sm text-muted-foreground">
        Showing {shown.length} of {plural(counts.teams, 'team')}.
      </p>
      {shown.length === 0 ? (
        <div className="space-y-2 rounded-lg border p-4">
          <p className="flex items-center gap-2">
            <CheckCircle2Icon aria-hidden="true" className="size-5 shrink-0" />
            No team matches these filters.
          </p>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              setFilters(NO_FILTERS)
            }}
          >
            Show every team
          </Button>
        </div>
      ) : (
        <OverviewTable teams={shown} overview={overview} sort={sort} onSort={setSort} />
      )}
    </div>
  )
}

function FilterBar({
  overview,
  filters,
  onChange,
}: {
  overview: EventOverview
  filters: Filters
  onChange: (filters: Filters) => void
}) {
  const attentionId = useId()
  const stageId = useId()
  const searchId = useId()
  const { counts } = overview
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-[auto_minmax(0,16rem)_minmax(0,20rem)] lg:items-end">
      <div className="flex min-h-10 items-center gap-2 sm:col-span-2 lg:col-span-1">
        <Checkbox
          id={attentionId}
          checked={filters.attentionOnly}
          onCheckedChange={(checked) => {
            onChange({ ...filters, attentionOnly: checked === true })
          }}
        />
        <Label htmlFor={attentionId} className="cursor-pointer">
          Only teams that need attention ({counts.needs_attention})
        </Label>
      </div>
      <div className="grid gap-2">
        <Label htmlFor={stageId}>Status</Label>
        <select
          id={stageId}
          className={`${inputClasses} h-10`}
          value={filters.stage}
          onChange={(e) => {
            onChange({ ...filters, stage: e.target.value as Filters['stage'] })
          }}
        >
          <option value="all">Every status ({counts.teams})</option>
          {/* Keep the chosen status listed even once no team is in it any more. */}
          {STAGES.filter((s) => counts.by_stage[s] || s === filters.stage).map((s) => (
            <option key={s} value={s}>
              {STAGE_LABELS[s]} ({counts.by_stage[s]})
            </option>
          ))}
        </select>
      </div>
      <div className="grid gap-2">
        <Label htmlFor={searchId}>Search teams</Label>
        <Input
          id={searchId}
          type="search"
          placeholder="Team name"
          value={filters.search}
          onChange={(e) => {
            onChange({ ...filters, search: e.target.value })
          }}
        />
      </div>
    </div>
  )
}

interface Column {
  id: string
  label: string
  sort?: SortKey
  cell: (team: TeamOverview, overview: EventOverview) => ReactNode
}

function Muted({ children }: { children: ReactNode }) {
  return <span className="block text-xs text-muted-foreground">{children}</span>
}

function SrOnly({ children }: { children: ReactNode }) {
  return <span className="sr-only">{children}</span>
}

const linkClass = cn('underline underline-offset-4 hover:text-primary', focusRing)

const COLUMNS: Column[] = [
  {
    id: 'actions',
    label: 'Actions',
    cell: (t, o) => <TeamRowActions team={t} overview={o} />,
  },
  {
    id: 'attention',
    label: 'Needs attention',
    sort: 'attention',
    cell: (t) =>
      t.attention.length === 0 ? (
        <span className="text-muted-foreground">On track</span>
      ) : (
        <ul
          className="flex w-72 min-w-72 flex-wrap gap-1"
          aria-label={`Why ${t.team_name} needs attention`}
        >
          {t.attention.map((a) => (
            <li key={a}>
              <Badge variant={ATTENTION_VARIANTS[a]}>{ATTENTION_LABELS[a]}</Badge>
            </li>
          ))}
        </ul>
      ),
  },
  {
    id: 'members',
    label: 'Members',
    sort: 'members',
    cell: (t) => (
      <>
        {t.members.total}
        <Muted>
          {t.members.builders} building, {t.members.participants} on the web
        </Muted>
      </>
    ),
  },
  {
    id: 'intake',
    label: 'Intake',
    sort: 'intake',
    cell: (t) => (
      <>
        {t.intake.complete} of {t.intake.total}
        <Muted>done</Muted>
      </>
    ),
  },
  {
    id: 'usernames',
    label: 'GitHub usernames',
    sort: 'usernames',
    cell: (t) => {
      const { missing, unverified } = t.usernames
      if (missing === 0 && unverified === 0)
        return <span className="text-muted-foreground">All set</span>
      const words = [
        missing > 0 && `${String(missing)} missing`,
        unverified > 0 && `${String(unverified)} not confirmed`,
      ].filter(Boolean)
      return (
        <a href={INTAKE_SECTION} className={linkClass}>
          {words.join(', ')} <SrOnly>in {t.team_name}: see who is coming</SrOnly>
        </a>
      )
    },
  },
  {
    id: 'setup',
    label: 'Setup',
    sort: 'setup',
    cell: (t) => {
      const failed = t.provisioning.parts.filter((p) => p.state === 'failed')
      const label = STAGE_LABELS[t.stage]
      return (
        <>
          {failed.length > 0 || t.stage === 'failed' ? (
            <a href={HOSTING_PANEL} className={linkClass}>
              {label} <SrOnly>for {t.team_name}: open team environments</SrOnly>
            </a>
          ) : (
            label
          )}
          {failed.length > 0 && (
            <Muted>Stuck: {failed.map((p) => p.part.replace('_', ' ')).join(', ')}</Muted>
          )}
          {t.provisioning.parts.length > 0 && failed.length === 0 && (
            <Muted>
              {t.provisioning.parts.filter((p) => p.state === 'succeeded').length} of{' '}
              {t.provisioning.parts.length} parts done
            </Muted>
          )}
        </>
      )
    },
  },
  {
    id: 'repo',
    label: 'Repository',
    sort: 'repo',
    cell: (t) =>
      t.repo.created && t.repo.url ? (
        <>
          <a href={t.repo.url} className={linkClass} target="_blank" rel="noreferrer">
            Created
            <SrOnly>: {t.team_name}’s repository on GitHub (opens in a new tab)</SrOnly>
          </a>
          {t.repo.problem && <Muted>Last sync failed</Muted>}
        </>
      ) : t.repo.requested ? (
        'Being created'
      ) : (
        <span className="text-muted-foreground">Not yet</span>
      ),
  },
  {
    id: 'invites',
    label: 'Invites',
    sort: 'invites',
    cell: (t) => {
      const i = t.invites
      if (i.invited === 0) return <span className="text-muted-foreground">None sent</span>
      return (
        <>
          {i.accepted} of {i.invited} accepted
          {i.pending > 0 && (
            <Muted>
              {i.pending} waiting
              {i.pending_over_24h > 0 && `, ${String(i.pending_over_24h)} over 24 h`}
            </Muted>
          )}
          {i.failed > 0 && <Muted>{i.failed} failed</Muted>}
        </>
      )
    },
  },
  {
    id: 'onboarded',
    label: 'Builders signed in',
    sort: 'onboarded',
    cell: (t) =>
      t.onboarding.builders === 0 ? (
        <span className="text-muted-foreground">No builders</span>
      ) : (
        <>
          {t.onboarding.onboarded} of {t.onboarding.builders}
          <Muted>with Creator</Muted>
        </>
      ),
  },
  {
    id: 'ai',
    label: 'AI usage',
    sort: 'ai',
    cell: (t) =>
      t.ai.status === 'not_set_up' ? (
        <span className="text-muted-foreground">Not set up</span>
      ) : (
        <div className="min-w-24 space-y-1">
          <span>
            {t.ai.percent_used}%{' '}
            <span className="text-xs text-muted-foreground">
              {LIMITING_LABELS[t.ai.limiting ?? 'budget']}
            </span>
          </span>
          <Progress
            value={t.ai.percent_used}
            className="h-1.5"
            aria-label={`${t.team_name} AI usage: ${String(t.ai.percent_used)}%`}
          />
        </div>
      ),
  },
  {
    id: 'design',
    label: 'Design usage',
    sort: 'design',
    cell: (t) =>
      !t.design ? (
        <span>
          <span aria-hidden="true" className="text-muted-foreground">
            —
          </span>
          <SrOnly>Not measured</SrOnly>
        </span>
      ) : t.design.status === 'not_set_up' ? (
        <span className="text-muted-foreground">Not set up</span>
      ) : (
        <div className="min-w-24 space-y-1">
          <span>
            {t.design.percent_used}%{' '}
            <span className="text-xs text-muted-foreground">
              {t.design.status === 'reached' ? 'searches paused' : 'of searches'}
            </span>
          </span>
          <Progress
            value={t.design.percent_used}
            className="h-1.5"
            aria-label={`${t.team_name} design usage: ${String(t.design.percent_used)}%`}
          />
        </div>
      ),
  },
  {
    id: 'deploy',
    label: 'Last deploy',
    sort: 'deploy',
    cell: (t, o) =>
      t.last_deploy ? (
        <>
          <a href={t.last_deploy.log_url} className={linkClass} target="_blank" rel="noreferrer">
            {t.last_deploy.status === 'succeeded'
              ? 'Succeeded'
              : t.last_deploy.status === 'failed'
                ? 'Failed'
                : 'In progress'}
            <SrOnly>: {t.team_name}’s deploy log (opens in a new tab)</SrOnly>
          </a>
          <Muted>
            {ago(t.last_deploy.finished_at ?? t.last_deploy.started_at, o.generated_at)}
          </Muted>
        </>
      ) : (
        <span className="text-muted-foreground">None yet</span>
      ),
  },
  {
    id: 'spend',
    label: 'Spend',
    sort: 'spend',
    cell: (t) =>
      t.ai.status === 'not_set_up' ? (
        <span className="text-muted-foreground">—</span>
      ) : (
        <>
          {usd(t.ai.used_usd)}
          <Muted>
            of {usd(t.ai.budget_usd, 0)} (cap {usd(t.ai.spend_cap_usd, 0)})
          </Muted>
        </>
      ),
  },
  {
    id: 'help',
    label: 'Help requests',
    sort: 'help',
    cell: (t) => {
      const open = t.help.open + t.help.in_progress
      if (open === 0) return <span className="text-muted-foreground">None open</span>
      return (
        <a href={HELP_PANEL} className={linkClass}>
          {t.help.open > 0 && `${String(t.help.open)} open`}
          {t.help.open > 0 && t.help.in_progress > 0 && ', '}
          {t.help.in_progress > 0 && `${String(t.help.in_progress)} in progress`}{' '}
          <SrOnly>from {t.team_name}: open the help inbox</SrOnly>
        </a>
      )
    },
  },
  {
    id: 'database',
    label: 'Database',
    sort: 'database',
    cell: (t) =>
      t.database ? (
        <>
          {megabytes(t.database.bytes)}
          <Muted>
            of {limitText(t.database.limit_mb)}
            {t.database.state === 'near_limit' && ', nearly full'}
            {t.database.state === 'read_only' && ', read-only'}
            {t.database.state === 'stopped' && ', stopped'}
          </Muted>
        </>
      ) : (
        <span className="text-muted-foreground">—</span>
      ),
  },
]

function SortButton({
  label,
  sortKey,
  sort,
  onSort,
}: {
  label: string
  sortKey: SortKey
  sort: Sort
  onSort: (sort: Sort) => void
}) {
  const active = sort.key === sortKey
  const Icon = !active
    ? ArrowUpDownIcon
    : sort.direction === 'ascending'
      ? ArrowUpIcon
      : ArrowDownIcon
  return (
    <button
      type="button"
      className={cn(
        '-mx-1 inline-flex items-center gap-1 rounded-sm px-1 py-0.5 hover:text-foreground',
        active && 'text-foreground',
        focusRing,
      )}
      onClick={() => {
        onSort({
          key: sortKey,
          direction:
            active && sort.direction === 'descending'
              ? 'ascending'
              : active
                ? 'descending'
                : sortKey === 'team'
                  ? 'ascending'
                  : 'descending',
        })
      }}
    >
      {label}
      <Icon aria-hidden="true" className="size-3.5" />
    </button>
  )
}

function OverviewTable({
  teams,
  overview,
  sort,
  onSort,
}: {
  teams: TeamOverview[]
  overview: EventOverview
  sort: Sort
  onSort: (sort: Sort) => void
}) {
  const headingId = useId()
  const ariaSort = (key?: SortKey) =>
    key && sort.key === key ? sort.direction : key ? ('none' as const) : undefined
  return (
    <div className="space-y-2">
      <h3 id={headingId} className="text-lg font-semibold">
        Readiness and usage
      </h3>
      {/* Our own scroll box: on small screens the table scrolls sideways, so the box takes
          keyboard focus (axe) and the team column stays put. */}
      <div
        role="region"
        aria-labelledby={headingId}
        tabIndex={0}
        className={cn('relative w-full overflow-x-auto rounded-md border', focusRing)}
      >
        <table aria-labelledby={headingId} className="w-full caption-bottom text-sm">
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead aria-sort={ariaSort('team')} className="sticky left-0 z-10 bg-card">
                <SortButton label="Team" sortKey="team" sort={sort} onSort={onSort} />
              </TableHead>
              {COLUMNS.map((c) => (
                <TableHead key={c.id} aria-sort={ariaSort(c.sort)}>
                  {c.sort ? (
                    <SortButton label={c.label} sortKey={c.sort} sort={sort} onSort={onSort} />
                  ) : (
                    c.label
                  )}
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {teams.map((t) => (
              <TableRow key={t.team_id} className="align-top">
                <TableHead
                  scope="row"
                  className="sticky left-0 z-10 h-auto max-w-48 min-w-32 bg-card py-3 align-top whitespace-normal text-foreground"
                >
                  <Link
                    to={`/teams/${t.team_id}`}
                    className={cn('font-medium break-words', linkClass)}
                  >
                    {t.team_name}
                  </Link>{' '}
                  <Muted>{STAGE_LABELS[t.stage]}</Muted>
                </TableHead>
                {COLUMNS.map((c) => (
                  <TableCell key={c.id} className="align-top whitespace-nowrap">
                    {c.cell(t, overview)}
                  </TableCell>
                ))}
              </TableRow>
            ))}
          </TableBody>
        </table>
      </div>
    </div>
  )
}
