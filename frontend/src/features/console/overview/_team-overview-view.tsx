import { ExternalLinkIcon, PanelRightOpenIcon, SearchIcon, UsersIcon } from 'lucide-react'
import { useMemo, useState, type ReactNode } from 'react'
import { useNavigate, useSearchParams } from 'react-router'

import { cn } from '../../../components/cn'
import { AvatarGroup } from '../../../components/ui/avatar'
import { Badge } from '../../../components/ui/badge'
import { Button } from '../../../components/ui/button'
import {
  DataTable,
  type DataTableColumn,
  type DataTableRowAction,
} from '../../../components/ui/data-table'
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
import { Input } from '../../../components/ui/input'
import { SegmentedControl } from '../../../components/ui/segmented-control'
import { LiveStatus, StatusDot } from '../../../components/ui/status-dot'
import { useEventAccess, type EventAccess, type TeamAccess } from '../../events/api'
import { useChosenEvent } from '../layout/console-event'
import { SectionError, SectionSkeleton } from '../layout/_states'
import { useOpenAction } from './_action-status'
import { plural } from './_intake-summary-api'
import { rowActionDefs, useActionContext } from './_team-action-defs'
import { TeamDrawer } from './_team-detail'
import {
  ago,
  ATTENTION_LABELS,
  ATTENTION_VARIANTS,
  byUrgency,
  filterTeams,
  LIMITING_LABELS,
  NO_TEAM_FILTERS,
  overviewErrorMessage,
  STAGE_LABELS,
  STAGE_STATUS,
  STAGES,
  urgencyScore,
  useTeamOverview,
  type EventOverview,
  type TeamFilters,
  type TeamOverview,
  type TeamView,
} from './_team-overview-api'
import { DEPLOY_STATUS } from '../../../lib/status-labels'

/** `?team=<id>`: the team open in the side drawer (C-05), so Back closes it and links open it. */
export const TEAM_PARAM = 'team'

/**
 * Console section "Teams" (E12.S1, OPS-01; C-02, C-04, C-05): every team of the chosen event in
 * one lean table, most urgent first, with quick filters, search and sortable columns. A row
 * opens the team in a side drawer with everything you can do for it; the "⋯" menu has the
 * actions that fit the row. Below `sm` the rows are cards, so nothing scrolls sideways.
 */
export function TeamOverviewSection() {
  const event = useChosenEvent()
  const overview = useTeamOverview(event.id)
  const access = useEventAccess(event.id)
  if (overview.isPending) return <SectionSkeleton label={`Loading the teams of ${event.name}`} />
  if (overview.isError) {
    return (
      <SectionError title="We couldn’t load the teams" onRetry={() => void overview.refetch()}>
        {overviewErrorMessage(overview.error)}
      </SectionError>
    )
  }
  return <OverviewView overview={overview.data} access={access.data} />
}

export function OverviewView({
  overview,
  access,
}: {
  overview: EventOverview
  access?: EventAccess
}) {
  const [filters, setFilters] = useState<TeamFilters>(NO_TEAM_FILTERS)
  const [params, setParams] = useSearchParams()
  const openId = params.get(TEAM_PARAM)
  const shown = useMemo(
    () => byUrgency(filterTeams(overview.teams, filters)),
    [overview.teams, filters],
  )
  const accessById = useMemo(
    () => new Map((access?.teams ?? []).map((t) => [t.team_id, t])),
    [access],
  )
  const ctx = useActionContext()
  const openAction = useOpenAction()
  const navigate = useNavigate()
  const { counts } = overview

  const openTeam = (id: string | null) => {
    setParams(
      (current) => {
        const next = new URLSearchParams(current)
        if (id) next.set(TEAM_PARAM, id)
        else next.delete(TEAM_PARAM)
        return next
      },
      { preventScrollReset: true },
    )
  }

  if (counts.teams === 0) {
    return (
      <EmptyState
        icon={<UsersIcon />}
        headingLevel={2}
        title="No teams yet"
        description="When teams register for this event, you’ll see how each one is doing here."
      />
    )
  }

  const rowActions = (team: TeamOverview): DataTableRowAction<TeamOverview>[] => {
    const defs = rowActionDefs(ctx, overview.event_id, team, accessById.get(team.team_id))
    return [
      {
        label: 'Open details',
        icon: <PanelRightOpenIcon aria-hidden="true" />,
        onSelect: () => {
          openTeam(team.team_id)
        },
      },
      {
        label: 'Open team page',
        icon: <ExternalLinkIcon aria-hidden="true" />,
        onSelect: () => void navigate(`/teams/${team.team_id}`),
      },
      ...defs.map((d) => ({
        label: `${d.def.label}…`,
        destructive: d.destructive,
        disabled: d.def.disabled,
        onSelect: () => {
          openAction(d.def)
        },
      })),
    ]
  }

  const chips: FilterChip[] = [
    ...(filters.stage !== 'all' && filters.view !== 'awaiting'
      ? [{ id: 'stage', label: 'Status', value: STAGE_LABELS[filters.stage] }]
      : []),
    ...(filters.search.trim() ? [{ id: 'search', label: 'Name', value: filters.search }] : []),
  ]
  const awaiting = counts.by_stage.awaiting_approval ?? 0

  return (
    <div className="grid min-w-0 gap-3">
      <p className="text-muted-foreground">
        {counts.needs_attention === 0
          ? `All ${plural(counts.teams, 'team')} are on track.`
          : `${String(counts.needs_attention)} of ${plural(counts.teams, 'team')} need attention.`}
      </p>
      <DataTable
        label="Teams"
        data={shown}
        columns={columns(overview, accessById)}
        getRowId={(t) => t.team_id}
        getRowLabel={(t) => t.team_name}
        initialSort={{ columnId: 'attention', direction: 'descending' }}
        onRowClick={(t) => {
          openTeam(t.team_id)
        }}
        activeRowId={openId}
        rowActions={rowActions}
        viewOptions
        toolbar={
          <>
            <SegmentedControl<TeamView>
              label="Show teams"
              value={filters.view}
              onValueChange={(view) => {
                setFilters({ ...filters, view })
              }}
              options={[
                { value: 'all', label: 'All', count: counts.teams },
                { value: 'attention', label: 'Needs attention', count: counts.needs_attention },
                ...(awaiting > 0 || filters.view === 'awaiting'
                  ? [{ value: 'awaiting' as const, label: 'To approve', count: awaiting }]
                  : []),
              ]}
            />
            <div className="relative w-full sm:w-56">
              <SearchIcon
                aria-hidden="true"
                className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
              />
              <Input
                type="search"
                aria-label="Search teams"
                placeholder="Search teams"
                className="pl-9"
                value={filters.search}
                onChange={(e) => {
                  setFilters({ ...filters, search: e.target.value })
                }}
              />
            </div>
            <StatusFilter overview={overview} filters={filters} onChange={setFilters} />
            <FilterChips
              filters={chips}
              onRemove={(id) => {
                setFilters(
                  id === 'stage' ? { ...filters, stage: 'all' } : { ...filters, search: '' },
                )
              }}
              onClearAll={() => {
                setFilters(NO_TEAM_FILTERS)
              }}
            />
          </>
        }
        empty={
          <EmptyState
            icon={<SearchIcon />}
            headingLevel={2}
            title="No team matches these filters"
            description="Try another name or status."
            action={
              <Button
                variant="outline"
                onClick={() => {
                  setFilters(NO_TEAM_FILTERS)
                }}
              >
                Show every team
              </Button>
            }
            className="border-0"
          />
        }
      />
      <p role="status" className="text-sm text-muted-foreground">
        Showing {shown.length} of {plural(counts.teams, 'team')}.
      </p>
      <TeamDrawer
        overview={overview}
        teams={shown.length > 0 ? shown : overview.teams}
        openId={openId}
        onOpen={openTeam}
      />
    </div>
  )
}

function StatusFilter({
  overview,
  filters,
  onChange,
}: {
  overview: EventOverview
  filters: TeamFilters
  onChange: (filters: TeamFilters) => void
}) {
  const { counts } = overview
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" size="sm" className="h-10 sm:h-9">
          {filters.stage === 'all' ? (
            'All statuses'
          ) : (
            <>
              Status: <span className="text-muted-foreground">{STAGE_LABELS[filters.stage]}</span>
            </>
          )}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-64">
        <DropdownMenuLabel>Show teams that are</DropdownMenuLabel>
        <DropdownMenuRadioGroup
          value={filters.stage}
          onValueChange={(value) => {
            const stage = STAGES.find((s) => s === value) ?? 'all'
            onChange({
              ...filters,
              stage,
              view: filters.view === 'awaiting' ? 'all' : filters.view,
            })
          }}
        >
          <DropdownMenuRadioItem value="all">Any status ({counts.teams})</DropdownMenuRadioItem>
          {/* Keep the chosen status listed even once no team is in it any more. */}
          {STAGES.filter((s) => counts.by_stage[s] || s === filters.stage).map((s) => (
            <DropdownMenuRadioItem key={s} value={s}>
              {STAGE_LABELS[s]} ({counts.by_stage[s] ?? 0})
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

function Muted({ children }: { children: ReactNode }) {
  return <span className="block text-xs text-muted-foreground">{children}</span>
}

/** A thin, decorative bar under a number that is already written out. */
function Bar({ percent, tone }: { percent: number; tone: 'ok' | 'warn' | 'danger' }) {
  return (
    <span aria-hidden="true" className="block h-1.5 w-full overflow-hidden rounded-full bg-muted">
      <span
        className={cn(
          'block h-full rounded-full',
          tone === 'ok' ? 'bg-success' : tone === 'warn' ? 'bg-warning' : 'bg-destructive',
        )}
        style={{ width: `${String(Math.min(100, Math.max(0, percent)))}%` }}
      />
    </span>
  )
}

/**
 * The team's people as faces with initials. The event's access list has no GitHub photos
 * (`MemberAccessOut`); only the team read does, so photos show in the team's drawer rather than
 * costing one read per row here.
 */
function members(access: TeamAccess | undefined) {
  return (access?.members ?? []).map((m) => ({ name: m.display_name }))
}

function columns(
  overview: EventOverview,
  accessById: Map<string, TeamAccess>,
): DataTableColumn<TeamOverview>[] {
  return [
    {
      id: 'team',
      header: 'Team',
      rowHeader: true,
      cell: (t) => <span className="break-words">{t.team_name}</span>,
      sortValue: (t) => t.team_name.toLocaleLowerCase(),
      className: 'min-w-36',
    },
    {
      id: 'status',
      header: 'Status',
      cell: (t) => (
        <span className="inline-flex flex-wrap items-center gap-1">
          <LiveStatus status={STAGE_STATUS[t.stage]}>{STAGE_LABELS[t.stage]}</LiveStatus>
          {accessById.get(t.team_id)?.suspension && <Badge variant="warning">AI paused</Badge>}
        </span>
      ),
      sortValue: (t) => STAGES.indexOf(t.stage),
    },
    {
      id: 'members',
      header: 'Members',
      cell: (t) => {
        const people = members(accessById.get(t.team_id))
        return (
          <span className="inline-flex items-center gap-2">
            {people.length > 0 && (
              <AvatarGroup
                people={people}
                max={3}
                size="sm"
                label={`${t.team_name}: ${people.map((p) => p.name).join(', ')}`}
              />
            )}
            <span className="tabular-nums">{t.members.total}</span>
          </span>
        )
      },
      sortValue: (t) => t.members.total,
      hideOnPhone: true,
    },
    {
      id: 'intake',
      header: 'Intake',
      cell: (t) => {
        const percent = t.intake.total > 0 ? (t.intake.complete / t.intake.total) * 100 : 0
        return (
          <span className="grid w-20 gap-1">
            <span className="tabular-nums">
              {t.intake.complete} of {t.intake.total}
            </span>
            <Bar percent={percent} tone={percent >= 100 ? 'ok' : 'warn'} />
          </span>
        )
      },
      sortValue: (t) => (t.intake.total > 0 ? t.intake.complete / t.intake.total : 1),
      hideOnPhone: true,
    },
    {
      id: 'deploy',
      header: 'Deploy',
      cell: (t) =>
        t.last_deploy ? (
          <span className="grid gap-0.5">
            <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
              <StatusDot
                status={
                  t.last_deploy.status === 'succeeded'
                    ? 'success'
                    : t.last_deploy.status === 'failed'
                      ? 'failed'
                      : 'running'
                }
              />
              {t.last_deploy.status === 'succeeded'
                ? 'Succeeded'
                : t.last_deploy.status === 'failed'
                  ? 'Failed'
                  : DEPLOY_STATUS.deploying}
            </span>
            <Muted>
              {ago(t.last_deploy.finished_at ?? t.last_deploy.started_at, overview.generated_at)}
            </Muted>
          </span>
        ) : (
          <span className="text-muted-foreground">{DEPLOY_STATUS.never_deployed}</span>
        ),
      sortValue: (t) => (t.last_deploy ? Date.parse(t.last_deploy.started_at) : 0),
      hideOnPhone: true,
    },
    {
      id: 'ai',
      header: 'AI usage',
      cell: (t) =>
        t.ai.status === 'not_set_up' ? (
          <span className="text-muted-foreground">Not set up</span>
        ) : (
          <span className="grid w-24 gap-1 max-sm:ml-auto">
            <span className="tabular-nums">
              {t.ai.percent_used}%{' '}
              <span className="text-xs text-muted-foreground">
                {LIMITING_LABELS[t.ai.limiting ?? 'budget']}
              </span>
            </span>
            <Bar
              percent={t.ai.percent_used}
              tone={t.ai.percent_used >= 100 ? 'danger' : t.ai.percent_used >= 80 ? 'warn' : 'ok'}
            />
          </span>
        ),
      sortValue: (t) => (t.ai.status === 'not_set_up' ? -1 : t.ai.percent_used),
    },
    {
      id: 'attention',
      header: 'Needs attention',
      cell: (t) => <AttentionChips team={t} className="max-sm:justify-end" />,
      sortValue: (t) => urgencyScore(t.attention),
      className: 'min-w-48',
    },
  ]
}

/** The two most urgent reasons as chips, then "+N" (all of them are read out). */
export function AttentionChips({
  team: t,
  max = 2,
  className,
}: {
  team: TeamOverview
  max?: number
  className?: string
}) {
  if (t.attention.length === 0) {
    // A rejected team isn't taking part: nothing to be on track for (#39).
    return (
      <span className="text-muted-foreground">
        {t.stage === 'rejected' ? 'Not taking part' : 'On track'}
      </span>
    )
  }
  const shown = t.attention.slice(0, max)
  const rest = t.attention.slice(max)
  return (
    <ul
      className={cn('flex flex-wrap gap-1', className)}
      aria-label={`Why ${t.team_name} needs attention`}
    >
      {shown.map((a) => (
        <li key={a}>
          <Badge variant={ATTENTION_VARIANTS[a]}>{ATTENTION_LABELS[a]}</Badge>
        </li>
      ))}
      {rest.length > 0 && (
        <li>
          <Badge variant="neutral" title={rest.map((a) => ATTENTION_LABELS[a]).join(', ')}>
            +{rest.length}
            <span className="sr-only">: {rest.map((a) => ATTENTION_LABELS[a]).join(', ')}</span>
          </Badge>
        </li>
      )}
    </ul>
  )
}
