import { useQueryClient } from '@tanstack/react-query'
import { EllipsisIcon, PauseIcon, PlayIcon, UsersIcon, XIcon } from 'lucide-react'
import { useState, type ReactNode } from 'react'

import { cn } from '../../components/cn'
import { Avatar } from '../../components/ui/avatar'
import { Button } from '../../components/ui/button'
import { DataTable, type DataTableColumn } from '../../components/ui/data-table'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '../../components/ui/dropdown-menu'
import { EmptyState } from '../../components/ui/empty-state'
import { ErrorState } from '../../components/ui/error-state'
import {
  Sheet,
  SheetBody,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '../../components/ui/sheet'
import { Skeleton } from '../../components/ui/skeleton'
import { focusRing } from '../../components/ui/styles'
import { toast } from '../../components/ui/toast'
import { useMediaQuery } from '../../components/ui/use-media-query'
import { HOME_QUERY_KEY } from '../home/api'
import { TeamStatusBadge } from '../teams/TeamStatusBadge'
import { AccessDialog, MemberAccessList, OffTeamSuspensions, PausedNote } from './AccessControls'
import {
  errorMessage,
  eventAccessQueryKey,
  eventQueryKey,
  EVENTS_QUERY_KEY,
  useEventAccess,
  useEventTeams,
  type Decision,
  type EventItem,
  type EventTeam,
  type TeamAccess,
} from './api'
import { DecisionDialog } from './DecisionDialog'
import { formatDateTime, formatNumber } from './format'

function plural(count: number, one: string, many: string): string {
  return `${formatNumber(count)} ${count === 1 ? one : many}`
}

/** What happened to the team, and when, in the event's time zone. */
function decisionLine(team: EventTeam, timeZone: string): string | null {
  if (team.status === 'withdrawn' && team.withdrawn_at)
    return `Withdrawn by the leader, ${formatDateTime(team.withdrawn_at, timeZone)}`
  if (!team.decided_at || team.status === 'pending') return null
  const when = formatDateTime(team.decided_at, timeZone)
  if (team.auto_approved) return `Approved automatically, ${when}`
  const who = team.decided_by_name ?? 'an event manager'
  return `${team.status === 'approved' ? 'Approved' : 'Rejected'} by ${who}, ${when}`
}

/** A dialog opened from a row's "…" menu (it has no button of its own). */
type OpenDialog =
  | { kind: 'decide'; team: EventTeam; decision: Decision }
  | { kind: 'access'; team: EventTeam }
  | null

interface Group {
  id: string
  title: string
  description?: string
  teams: EventTeam[]
}

/**
 * The event's teams for its managers (E05.S4): those waiting for approval first, each with
 * Approve and Reject in reach (also on phones, where rows become cards: audit E-01), then the
 * approved ones, then the rest. Opening a team shows its members in a side panel, where managers
 * suspend and restore AI access for a builder (GW-08); the row's "…" menu has the rest.
 */
export function EventTeams({ event }: { event: EventItem }) {
  const client = useQueryClient()
  const teams = useEventTeams(event.id)
  const access = useEventAccess(event.id)
  const wide = useMediaQuery('(min-width: 40rem)')
  const [dialog, setDialog] = useState<OpenDialog>(null)
  const [openTeamId, setOpenTeamId] = useState<string | null>(null)
  const accessOf = new Map((access.data?.teams ?? []).map((t) => [t.team_id, t]))

  const announce = (words: string) => {
    toast.success(words)
  }
  const onDecided = (team: EventTeam) => {
    announce(
      team.status === 'approved'
        ? `${team.name} is approved. We've emailed the team leader.`
        : `${team.name} was rejected. We've emailed the team leader your reason.`,
    )
    // The team list, and the event's counts (here, in the events list and on the home page).
    void client.invalidateQueries({ queryKey: eventQueryKey(event.id) })
    void client.invalidateQueries({ queryKey: EVENTS_QUERY_KEY, exact: true })
    void client.invalidateQueries({ queryKey: HOME_QUERY_KEY })
  }
  const onAccessChanged = (words: string) => {
    announce(words)
    void client.invalidateQueries({ queryKey: eventAccessQueryKey(event.id) })
  }

  if (teams.isPending) return <TeamsSkeleton />
  if (teams.isError) {
    return (
      <ErrorState
        headingLevel={2}
        title="We couldn't load the teams"
        reason={errorMessage(teams.error)}
        primaryAction={
          <Button variant="outline" onClick={() => void teams.refetch()}>
            Try again
          </Button>
        }
        className="py-8 sm:py-10"
      />
    )
  }

  const data = teams.data
  const decide = data.decisions_open
  const groups: Group[] = [
    {
      id: 'waiting',
      title: 'Waiting for approval',
      teams: data.teams.filter((t) => t.status === 'pending'),
    },
    {
      id: 'approved',
      title: 'Approved',
      teams: data.teams.filter((t) => t.status === 'approved'),
    },
    {
      id: 'other',
      title: 'Not approved or withdrawn',
      teams: data.teams.filter((t) => t.status === 'rejected' || t.status === 'withdrawn'),
    },
  ].filter((g) => g.teams.length > 0)

  const openTeam = data.teams.find((t) => t.id === openTeamId) ?? null
  const menuFor = (team: EventTeam) => {
    const items: { label: string; icon: ReactNode; destructive?: boolean; run: () => void }[] = []
    const ai = accessOf.get(team.id)
    const open = decide && team.status !== 'withdrawn'
    if (ai && (team.status === 'approved' || ai.suspension)) {
      items.push({
        label: ai.suspension ? 'Restore AI access' : 'Suspend AI access',
        icon: ai.suspension ? <PlayIcon aria-hidden="true" /> : <PauseIcon aria-hidden="true" />,
        destructive: !ai.suspension,
        run: () => {
          setDialog({ kind: 'access', team })
        },
      })
    }
    if (open && team.status === 'approved') {
      items.push({
        label: 'Reject team',
        icon: <XIcon aria-hidden="true" />,
        destructive: true,
        run: () => {
          setDialog({ kind: 'decide', team, decision: 'reject' })
        },
      })
    }
    return items
  }

  return (
    <div className="grid gap-section">
      <p className="text-sm text-muted-foreground">
        {!decide
          ? "This event has ended, so teams can't be approved or rejected."
          : event.auto_approve_teams
            ? `Teams are approved automatically as they register, up to ${formatNumber(event.max_teams)}. You can still reject a team.`
            : 'You approve each team. Its builders get access to Claude Code once it is approved.'}
      </p>
      {data.teams.length === 0 && (
        <EmptyState
          headingLevel={2}
          icon={<UsersIcon />}
          title="No teams yet"
          description="Teams appear here as their leaders register them. Share the event with team leaders so they can register."
        />
      )}
      {groups.map((group) => (
        <section key={group.id} aria-labelledby={`teams-${group.id}`} className="grid gap-3">
          <div className="grid gap-1">
            <h2 id={`teams-${group.id}`} className="type-h3 flex items-center gap-2">
              {group.title}
              <span className="rounded-full bg-muted px-2 text-xs leading-5 font-medium text-muted-foreground tabular-nums">
                {group.teams.length}
              </span>
            </h2>
            {group.description && (
              <p className="text-sm text-muted-foreground">{group.description}</p>
            )}
          </div>
          {wide ? (
            <TeamsTable
              label={group.title}
              teams={group.teams}
              event={event}
              decide={decide}
              accessOf={accessOf}
              onDecided={onDecided}
              onOpen={setOpenTeamId}
              menuFor={menuFor}
            />
          ) : (
            <TeamCards
              label={group.title}
              teams={group.teams}
              event={event}
              decide={decide}
              accessOf={accessOf}
              onDecided={onDecided}
              onOpen={setOpenTeamId}
              menuFor={menuFor}
            />
          )}
        </section>
      ))}
      {access.data && (
        <OffTeamSuspensions
          eventId={event.id}
          people={access.data.off_team}
          timeZone={event.timezone}
          onChanged={onAccessChanged}
        />
      )}

      <TeamSheet
        team={openTeam}
        event={event}
        access={openTeam ? accessOf.get(openTeam.id) : undefined}
        onClose={() => {
          setOpenTeamId(null)
        }}
        onAccessChanged={onAccessChanged}
      />
      {dialog?.kind === 'decide' && (
        <DecisionDialog
          team={dialog.team}
          decision={dialog.decision}
          open
          onOpenChange={(next) => {
            if (!next) setDialog(null)
          }}
          onDecided={onDecided}
        />
      )}
      {dialog?.kind === 'access' && (
        <AccessDialog
          target={{ eventId: event.id, teamId: dialog.team.id }}
          name={dialog.team.name}
          suspended={accessOf.get(dialog.team.id)?.suspension != null}
          isTeam
          open
          onOpenChange={(next) => {
            if (!next) setDialog(null)
          }}
          onChanged={onAccessChanged}
        />
      )}
    </div>
  )
}

interface ListProps {
  label: string
  teams: EventTeam[]
  event: EventItem
  decide: boolean
  accessOf: Map<string, TeamAccess>
  onDecided: (team: EventTeam) => void
  onOpen: (teamId: string) => void
  menuFor: (
    team: EventTeam,
  ) => { label: string; icon: ReactNode; destructive?: boolean; run: () => void }[]
}

function Decisions({
  team,
  decide,
  onDecided,
  fullWidth = false,
}: {
  team: EventTeam
  decide: boolean
  onDecided: (team: EventTeam) => void
  fullWidth?: boolean
}) {
  if (!decide || team.status === 'withdrawn' || team.status === 'approved') return null
  return (
    <>
      <DecisionDialog team={team} decision="approve" onDecided={onDecided} fullWidth={fullWidth} />
      {team.status === 'pending' && (
        <DecisionDialog team={team} decision="reject" onDecided={onDecided} fullWidth={fullWidth} />
      )}
    </>
  )
}

function RowMenu({ team, items }: { team: EventTeam; items: ReturnType<ListProps['menuFor']> }) {
  if (items.length === 0) return null
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" aria-label={`More for ${team.name}`}>
          <EllipsisIcon aria-hidden="true" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {items.map((item) => (
          <DropdownMenuItem
            key={item.label}
            variant={item.destructive ? 'destructive' : 'default'}
            onSelect={item.run}
          >
            {item.icon}
            {item.label}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

function StatusCell({ team, event, ai }: { team: EventTeam; event: EventItem; ai?: TeamAccess }) {
  const line = decisionLine(team, event.timezone)
  return (
    <div className="grid justify-items-start gap-1">
      {team.status === 'pending' ? (
        <span className="text-sm text-muted-foreground">
          Registered {formatDateTime(team.created_at, event.timezone)}
        </span>
      ) : (
        <TeamStatusBadge status={team.status} />
      )}
      {line && <p className="text-xs text-muted-foreground">{line}</p>}
      {ai && <PausedNote suspension={ai.suspension} timeZone={event.timezone} />}
      {team.decision_reason && (
        <p className="line-clamp-2 max-w-prose text-xs whitespace-pre-line">
          <span className="text-muted-foreground">
            {team.status === 'rejected' ? 'Reason: ' : 'Note: '}
          </span>
          {team.decision_reason}
        </p>
      )}
    </div>
  )
}

/** Desktop and tablets: a table, the team's name opens its panel. */
function TeamsTable({
  label,
  teams,
  event,
  decide,
  accessOf,
  onDecided,
  onOpen,
  menuFor,
}: ListProps) {
  const columns: DataTableColumn<EventTeam>[] = [
    {
      id: 'team',
      header: 'Team',
      rowHeader: true,
      cell: (team) => team.name,
      sortValue: (team) => team.name,
    },
    {
      id: 'leader',
      header: 'Leader',
      cell: (team) => (
        <span className="flex items-center gap-2">
          <Avatar name={team.leader_name} size="xs" />
          {team.leader_name}
        </span>
      ),
      sortValue: (team) => team.leader_name,
    },
    {
      id: 'people',
      header: 'People',
      cell: (team) => (
        <span className="whitespace-nowrap">
          {plural(team.members, 'person', 'people')}
          <span className="text-muted-foreground">
            {' · '}
            {plural(team.builders, 'builder', 'builders')}
          </span>
        </span>
      ),
      sortValue: (team) => team.members,
    },
    {
      id: 'status',
      header: 'Status',
      cell: (team) => <StatusCell team={team} event={event} ai={accessOf.get(team.id)} />,
    },
    {
      id: 'actions',
      header: 'Actions',
      className: 'w-0 text-right',
      cell: (team) => (
        <div className="flex items-center justify-end gap-2" data-testid={`team-row-${team.id}`}>
          <Decisions team={team} decide={decide} onDecided={onDecided} />
          <RowMenu team={team} items={menuFor(team)} />
        </div>
      ),
    },
  ]
  return (
    <DataTable
      label={label}
      data={teams}
      columns={columns}
      getRowId={(team) => team.id}
      getRowLabel={(team) => team.name}
      onRowClick={(team) => {
        onOpen(team.id)
      }}
    />
  )
}

/**
 * Phones: one card per team with Approve and Reject as a full-width row of 44px buttons, so a
 * manager can decide from their phone (audit E-01).
 */
function TeamCards({
  label,
  teams,
  event,
  decide,
  accessOf,
  onDecided,
  onOpen,
  menuFor,
}: ListProps) {
  return (
    <ul aria-label={label} className="grid gap-2">
      {teams.map((team) => {
        const items = menuFor(team)
        const deciding = decide && team.status !== 'withdrawn' && team.status !== 'approved'
        return (
          <li
            key={team.id}
            data-testid={`team-row-${team.id}`}
            className="grid gap-3 rounded-lg border bg-card p-4"
          >
            <div className="flex items-start gap-3">
              <div className="grid min-w-0 flex-1 gap-1">
                <h3 className="type-h3 min-w-0">
                  <button
                    type="button"
                    onClick={() => {
                      onOpen(team.id)
                    }}
                    className={cn(
                      'cursor-pointer rounded-sm text-left underline-offset-4 hover:underline',
                      focusRing,
                    )}
                  >
                    {team.name}
                  </button>
                </h3>
                <p className="text-sm text-muted-foreground">
                  {team.leader_name} · {plural(team.members, 'person', 'people')},{' '}
                  {plural(team.builders, 'builder', 'builders')}
                </p>
              </div>
              <div className="-my-1 -mr-2">
                <RowMenu team={team} items={items} />
              </div>
            </div>
            <StatusCell team={team} event={event} ai={accessOf.get(team.id)} />
            {deciding && (
              <div className="flex gap-2">
                <Decisions team={team} decide={decide} onDecided={onDecided} fullWidth />
              </div>
            )}
          </li>
        )
      })}
    </ul>
  )
}

/** A team's details and members, beside the list. */
function TeamSheet({
  team,
  event,
  access,
  onClose,
  onAccessChanged,
}: {
  team: EventTeam | null
  event: EventItem
  access?: TeamAccess
  onClose: () => void
  onAccessChanged: (words: string) => void
}) {
  return (
    <Sheet
      open={team !== null}
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
    >
      {team && (
        <SheetContent size="lg">
          <SheetHeader>
            <SheetTitle>{team.name}</SheetTitle>
            <SheetDescription>
              Led by {team.leader_name} · {plural(team.members, 'person', 'people')},{' '}
              {plural(team.builders, 'builder', 'builders')}
            </SheetDescription>
          </SheetHeader>
          <SheetBody>
            <StatusCell team={team} event={event} ai={access} />
            <section aria-labelledby="sheet-members" className="grid gap-2">
              <h3 id="sheet-members" className="type-h4">
                Members
              </h3>
              {access ? (
                <MemberAccessList
                  eventId={event.id}
                  team={access}
                  timeZone={event.timezone}
                  onChanged={onAccessChanged}
                />
              ) : (
                <p className="text-sm text-muted-foreground">
                  Members show here once AI access details load.
                </p>
              )}
            </section>
          </SheetBody>
        </SheetContent>
      )}
    </Sheet>
  )
}

function TeamsSkeleton() {
  return (
    <div className="grid gap-3" aria-busy="true">
      <p role="status" className="sr-only">
        Loading the teams…
      </p>
      <Skeleton className="h-4 w-48" />
      <div className="grid divide-y rounded-lg border">
        {[0, 1, 2].map((i) => (
          <div key={i} className="flex items-center gap-4 p-4">
            <Skeleton className="h-4 w-40" />
            <Skeleton className="h-4 w-24" />
            <Skeleton className="ml-auto h-9 w-40" />
          </div>
        ))}
      </div>
    </div>
  )
}
