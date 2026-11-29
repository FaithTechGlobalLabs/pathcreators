import { useQueryClient } from '@tanstack/react-query'
import { AlertTriangleIcon, DatabaseIcon, ServerIcon } from 'lucide-react'
import { useId, useState } from 'react'

import { Alert, AlertDescription, AlertTitle } from '../../../components/ui/alert'
import { Badge } from '../../../components/ui/badge'
import { Button } from '../../../components/ui/button'
import { EmptyState } from '../../../components/ui/empty-state'
import { Label } from '../../../components/ui/label'
import { inputClasses } from '../../../components/ui/styles'
import { useEvents, type EventItem } from '../../events/api'
import type { ConsolePanel } from '../registry'
import {
  databaseMaintenance,
  envBadgeVariant,
  environmentsQueryKey,
  errorMessage,
  formatSize,
  formatTime,
  isStuck,
  PART_STATE,
  reprovisionPart,
  retryFailed,
  pendingMaintenance,
  sizeFlag,
  sizeLevel,
  sizeSummary,
  startProvisioning,
  useEnvironments,
  type Environment,
  type Environments,
  type MaintenanceAction,
  type Part,
  type SizeLevel,
} from './_team-environments-api'
import { ConfirmAction } from './_team-environments-confirm'

/** The event that is on now, else the next one, else the most recent (the list is soonest first). */
function defaultEvent(events: EventItem[]): EventItem | undefined {
  return (
    events.find((e) => e.status === 'open') ??
    events.find((e) => e.status === 'upcoming') ??
    events.at(-1)
  )
}

/** Console panel: each approved team's hosting space and database, with retry and repair. */
export function TeamEnvironmentsPanel() {
  const events = useEvents()
  const [chosen, setChosen] = useState('')
  const selectId = useId()

  if (events.isPending) {
    return (
      <p role="status" className="text-sm text-muted-foreground">
        Loading your events…
      </p>
    )
  }
  if (events.isError) {
    return (
      <div className="space-y-2">
        <p role="alert" className="text-sm">
          We couldn't load your events. {errorMessage(events.error)}
        </p>
        <Button variant="outline" size="sm" onClick={() => void events.refetch()}>
          Try again
        </Button>
      </div>
    )
  }
  const list = events.data
  const event = list.find((e) => e.id === chosen) ?? defaultEvent(list)
  if (!event) {
    return (
      <p className="text-sm text-muted-foreground">
        You don't manage any events, so there are no team environments to show. Ask a FaithTech
        admin if you think you should manage one.
      </p>
    )
  }

  return (
    <div className="space-y-4">
      {list.length > 1 && (
        <div className="grid gap-2">
          <Label htmlFor={selectId}>Event</Label>
          <select
            id={selectId}
            className={`${inputClasses} h-10`}
            value={event.id}
            onChange={(e) => {
              setChosen(e.target.value)
            }}
          >
            {list.map((e) => (
              <option key={e.id} value={e.id}>
                {e.name}
              </option>
            ))}
          </select>
        </div>
      )}
      <EventEnvironments key={event.id} event={event} />
    </div>
  )
}

function EventEnvironments({ event }: { event: EventItem }) {
  const client = useQueryClient()
  const environments = useEnvironments(event.id)
  const [busy, setBusy] = useState<string | null>(null)
  const [problems, setProblems] = useState<Record<string, string>>({})

  const key = environmentsQueryKey(event.id)

  /** Run an action for one team, then refresh. Rethrows so a confirm dialog can show it. */
  const act = async (teamId: string, action: () => Promise<Environment>) => {
    setBusy(teamId)
    setProblems((current) =>
      Object.fromEntries(Object.entries(current).filter(([id]) => id !== teamId)),
    )
    try {
      const updated = await action()
      client.setQueryData<Environments>(key, (old) =>
        old
          ? {
              ...old,
              environments: old.environments.some((e) => e.team_id === updated.team_id)
                ? old.environments.map((e) => (e.team_id === updated.team_id ? updated : e))
                : [...old.environments, updated],
              approved_without_environment: old.approved_without_environment.filter(
                (t) => t.team_id !== updated.team_id,
              ),
            }
          : old,
      )
    } finally {
      setBusy(null)
      void client.invalidateQueries({ queryKey: key })
    }
  }

  /** The same, for buttons without a dialog: the problem shows next to the team. */
  const actInline = (teamId: string, action: () => Promise<Environment>) => {
    act(teamId, action).catch((error: unknown) => {
      setProblems((current) => ({ ...current, [teamId]: errorMessage(error) }))
    })
  }

  if (environments.isPending) {
    return (
      <p role="status" className="text-sm text-muted-foreground">
        Loading team environments…
      </p>
    )
  }
  if (environments.isError) {
    return (
      <div className="space-y-2">
        <p role="alert" className="text-sm">
          We couldn't load the team environments for {event.name}.{' '}
          {errorMessage(environments.error)}
        </p>
        <Button variant="outline" size="sm" onClick={() => void environments.refetch()}>
          Try again
        </Button>
      </div>
    )
  }

  const data = environments.data
  const enabled = data.provisioning_enabled
  const nothing = data.environments.length === 0 && data.approved_without_environment.length === 0

  return (
    <div className="space-y-4">
      {!enabled && (
        <Alert variant="warning">
          <AlertTriangleIcon aria-hidden="true" />
          <AlertTitle>Provisioning isn't running on this server.</AlertTitle>
          <AlertDescription>
            You can still see where each team is, but nothing can be started, retried or repaired
            from here. Ask a FaithTech admin to switch it on.
          </AlertDescription>
        </Alert>
      )}
      <DatabaseSpaceSummary environments={data.environments} />
      {nothing ? (
        <EmptyState
          icon={<ServerIcon />}
          title="No teams to set up yet"
          description="Each approved team gets a hosting space and a database. Teams show up here once they're approved."
        />
      ) : (
        <ul aria-label={`Teams for ${event.name}`} className="space-y-3">
          {data.environments.map((env) => (
            <TeamItem
              key={env.team_id}
              env={env}
              timeZone={event.timezone}
              enabled={enabled}
              busy={busy === env.team_id}
              problem={problems[env.team_id]}
              onRetry={() => {
                actInline(env.team_id, () => retryFailed(client, env.team_id))
              }}
              onReprovision={(part) =>
                act(env.team_id, () => reprovisionPart(client, env.team_id, part))
              }
              onMaintenance={(action) =>
                act(env.team_id, () => databaseMaintenance(client, env.team_id, action))
              }
            />
          ))}
          {data.approved_without_environment.map(({ team_id: teamId, team_name: teamName }) => (
            <WaitingItem
              key={teamId}
              teamName={teamName}
              enabled={enabled}
              busy={busy === teamId}
              problem={problems[teamId]}
              onStart={() => {
                actInline(teamId, () => startProvisioning(client, teamId))
              }}
            />
          ))}
        </ul>
      )}
    </div>
  )
}

/** Names joined for a sentence: `Lumen`, `Lumen and Orbit`, `Lumen, Nova and Orbit`. */
function joinNames(names: string[]): string {
  if (names.length <= 1) return names.join('')
  return `${names.slice(0, -1).join(', ')} and ${names.at(-1) ?? ''}`
}

/** The event's teams at and near their database size limit, at a glance (DATA-03). */
function DatabaseSpaceSummary({ environments }: { environments: Environment[] }) {
  const { at_limit: full, near_limit: near, cleanup } = sizeSummary(environments)
  if (full.length === 0 && near.length === 0 && cleanup.length === 0) return null
  const count = (n: number) => (n === 1 ? '1 team' : `${String(n)} teams`)
  return (
    <Alert variant="warning" aria-label="Database space">
      <DatabaseIcon aria-hidden="true" />
      <AlertTitle>Database space</AlertTitle>
      <AlertDescription>
        <ul className="space-y-1">
          {full.length > 0 && (
            <li>
              <span className="font-semibold">
                {count(full.length)} at the limit: {joinNames(full)}.
              </span>{' '}
              {full.length === 1 ? 'It' : 'They'} can't save anything new until data is deleted or
              the limit is raised.
            </li>
          )}
          {cleanup.length > 0 && (
            <li>
              <span className="font-semibold">
                {count(cleanup.length)} in a cleanup window, writes allowed: {joinNames(cleanup)}.
              </span>
            </li>
          )}
          {near.length > 0 && (
            <li>
              <span className="font-semibold">
                {count(near.length)} near the limit (80% or more): {joinNames(near)}.
              </span>
            </li>
          )}
        </ul>
      </AlertDescription>
    </Alert>
  )
}

const SIZE_BADGE: Record<SizeLevel, string> = {
  cleanup: 'Cleanup window, writes allowed',
  at_limit: 'Database full',
  near_limit: 'Database nearly full',
}

const BADGE_VARIANT = {
  cleanup: 'info',
  at_limit: 'destructive',
  near_limit: 'warning',
} as const satisfies Record<SizeLevel, string>

function Problem({ text }: { text: string | undefined }) {
  if (!text) return null
  return (
    <p role="alert" className="text-sm font-medium text-destructive">
      {text}
    </p>
  )
}

function TeamItem({
  env,
  timeZone,
  enabled,
  busy,
  problem,
  onRetry,
  onReprovision,
  onMaintenance,
}: {
  env: Environment
  timeZone: string
  enabled: boolean
  busy: boolean
  problem: string | undefined
  onRetry: () => void
  onReprovision: (part: string) => Promise<unknown>
  onMaintenance: (action: MaintenanceAction) => Promise<unknown>
}) {
  const stuck = env.parts.some(isStuck)
  const level = sizeLevel(env.database_size)
  return (
    <li className="space-y-3 rounded-md border p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="font-semibold break-all">{env.team_name}</h3>
          <Badge variant={envBadgeVariant(env.state)}>{env.state_label}</Badge>
          {level && <Badge variant={BADGE_VARIANT[level]}>{SIZE_BADGE[level]}</Badge>}
        </div>
        {stuck && (
          <Button
            size="sm"
            aria-label={busy ? `Retrying ${env.team_name}` : `Retry ${env.team_name}`}
            disabled={!enabled || busy}
            onClick={onRetry}
          >
            {busy ? 'Retrying…' : 'Retry'}
          </Button>
        )}
      </div>
      {env.scheduled_for && (
        <p className="text-sm">
          Scheduled for {formatTime(env.scheduled_for, timeZone)}: we set the team up a few days
          before AI access opens, so nothing costs money before then.
        </p>
      )}
      {env.last_error && env.state === 'failed' && (
        <p className="text-sm break-words">
          <span className="font-medium">Last error:</span> {env.last_error}
        </p>
      )}
      <ul aria-label={`Parts of ${env.team_name}'s environment`} className="space-y-2">
        {env.parts.map((part) => (
          <PartItem
            key={part.part}
            part={part}
            teamName={env.team_name}
            timeZone={timeZone}
            enabled={enabled}
            busy={busy}
            onReprovision={() => onReprovision(part.part)}
          />
        ))}
      </ul>
      <DatabaseSizeRow
        env={env}
        timeZone={timeZone}
        enabled={enabled}
        busy={busy}
        onMaintenance={onMaintenance}
      />
      <Problem text={problem} />
    </li>
  )
}

function PartItem({
  part,
  teamName,
  timeZone,
  enabled,
  busy,
  onReprovision,
}: {
  part: Part
  teamName: string
  timeZone: string
  enabled: boolean
  busy: boolean
  onReprovision: () => Promise<unknown>
}) {
  const state = PART_STATE[part.state]
  const lowerTitle = part.title.toLowerCase()
  return (
    <li className="space-y-1 rounded-md bg-muted p-2 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-medium">{part.title}</span>
          <Badge variant={state.variant}>{state.label}</Badge>
          {part.attempts > 0 && (
            <span className="text-muted-foreground">
              {part.attempts === 1 ? '1 attempt' : `${String(part.attempts)} attempts`}
            </span>
          )}
        </div>
        <ConfirmAction
          label="Re-provision"
          accessibleLabel={`Re-provision ${part.title} for ${teamName}`}
          title={`Set up ${teamName}'s ${lowerTitle} again?`}
          description={`This runs the ${lowerTitle} setup again from the start. It repairs anything that is missing and leaves the rest as it is, so the team keeps its data.`}
          confirmLabel="Re-provision"
          pendingLabel="Starting…"
          disabled={!enabled || busy || part.state === 'in_progress'}
          onConfirm={onReprovision}
        />
      </div>
      {part.state === 'retrying' && part.next_attempt_at && (
        <p className="text-muted-foreground">
          Next try at {formatTime(part.next_attempt_at, timeZone)}
        </p>
      )}
      {isStuck(part) && part.last_error && (
        <p className="break-words">
          <span className="font-medium">Last error:</span> {part.last_error}
        </p>
      )}
    </li>
  )
}

const SIZE_HELP: Partial<Record<Environment['database_size']['state'], string>> = {
  near_limit: 'The team has used most of its database space.',
  read_only: 'The team can read its data but not save anything new until it deletes some.',
  stopped: "The team can't connect to its database until it's back under the limit.",
  cleanup:
    'The team can delete data now. Compact the database afterwards so the space is freed, then end the cleanup.',
}

function DatabaseSizeRow({
  env,
  timeZone,
  enabled,
  busy,
  onMaintenance,
}: {
  env: Environment
  timeZone: string
  enabled: boolean
  busy: boolean
  onMaintenance: (action: MaintenanceAction) => Promise<unknown>
}) {
  const size = env.database_size
  const flag = sizeFlag(size, timeZone)
  const databaseReady = env.parts.some((p) => p.part === 'database' && p.state === 'succeeded')
  if (!flag && size.bytes === null) return null
  const name = env.team_name
  const disabled = !enabled || busy || size.maintenance_pending !== null
  return (
    <div className="space-y-2 text-sm">
      <p>
        <span className="font-medium">Database size:</span> {formatSize(size)}
      </p>
      {pendingMaintenance(size) && (
        <p role="status" className="text-muted-foreground">
          {pendingMaintenance(size)}
        </p>
      )}
      {size.maintenance_error && (
        <p role="alert" className="font-medium text-destructive">
          The last maintenance action failed: {size.maintenance_error}
        </p>
      )}
      {flag && (
        <div className="space-y-2 rounded-md bg-warning p-2 text-warning-foreground">
          <p className="flex items-start gap-2 font-medium">
            <AlertTriangleIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
            <span>{flag}</span>
          </p>
          {SIZE_HELP[size.state] && <p>{SIZE_HELP[size.state]}</p>}
          {databaseReady && (
            <div className="flex flex-wrap gap-2">
              {size.state !== 'cleanup' && (
                <ConfirmAction
                  label="Open cleanup window"
                  accessibleLabel={`Open cleanup window for ${name}`}
                  title={`Open a cleanup window for ${name}?`}
                  description="This unlocks the team's database for a while so they can delete data, even if it's over its size limit. The size check leaves it alone until the window ends."
                  confirmLabel="Open cleanup window"
                  pendingLabel="Opening…"
                  disabled={disabled}
                  onConfirm={() => onMaintenance('cleanup')}
                />
              )}
              <ConfirmAction
                label="Compact"
                accessibleLabel={`Compact ${name}'s database`}
                title={`Compact ${name}'s database?`}
                description="Deleted data doesn't free space by itself. Compacting rewrites the database to give that space back. It can take a few minutes, and the team's database may be slow while it runs."
                confirmLabel="Compact"
                pendingLabel="Compacting…"
                disabled={disabled}
                onConfirm={() => onMaintenance('compact')}
              />
              {size.state === 'cleanup' && (
                <ConfirmAction
                  label="End cleanup"
                  accessibleLabel={`End cleanup for ${name}`}
                  title={`End the cleanup window for ${name}?`}
                  description="This checks the database size again straight away. If it's still over the limit, it goes back to read-only."
                  confirmLabel="End cleanup"
                  pendingLabel="Ending…"
                  disabled={disabled}
                  onConfirm={() => onMaintenance('end')}
                />
              )}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

function WaitingItem({
  teamName,
  enabled,
  busy,
  problem,
  onStart,
}: {
  teamName: string
  enabled: boolean
  busy: boolean
  problem: string | undefined
  onStart: () => void
}) {
  return (
    <li className="space-y-2 rounded-md border border-dashed p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="font-semibold">{teamName}</h3>
          <Badge variant="secondary">Approved, not started yet</Badge>
        </div>
        <Button
          size="sm"
          aria-label={busy ? `Starting ${teamName}` : `Start provisioning for ${teamName}`}
          disabled={!enabled || busy}
          onClick={onStart}
        >
          {busy ? 'Starting…' : 'Start provisioning'}
        </Button>
      </div>
      <Problem text={problem} />
    </li>
  )
}

export const panel: ConsolePanel = {
  id: 'team-environments',
  title: 'Team environments',
  order: 20,
  Component: TeamEnvironmentsPanel,
}
