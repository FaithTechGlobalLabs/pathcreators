import { ExternalLinkIcon, GitCommitHorizontalIcon, RotateCwIcon } from 'lucide-react'

import { ApiError } from '../../../app/auth/session'
import { Alert, AlertTitle } from '../../../components/ui/alert'
import { Button } from '../../../components/ui/button'
import { buttonVariants } from '../../../components/ui/button-variants'
import { CopyField } from '../../../components/ui/copy-button'
import { EmptyState } from '../../../components/ui/empty-state'
import { LiveStatus } from '../../../components/ui/status-dot'
import { Timeline, type TimelineItem } from '../../../components/ui/timeline'
import { errorMessage, useTeam } from '../../teams/api'
import { eventHasEnded } from '../layout/phase'
import { formatWhen, linkClass } from '../../teams/format'
import { SectionLink } from '../layout/SectionLink'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'
import { SectionSkeleton } from './_skeleton'
import {
  APP_STATE,
  deployLabel,
  safeUrl,
  useTeamDeployments,
  type Deployment,
  type TeamDeployments,
} from './_status-api'

export type { Deployment, TeamDeployments } from './_status-api'

const TONE = {
  running: 'info',
  success: 'success',
  failed: 'destructive',
  idle: 'default',
} as const

function LogLink({
  deployment,
  children,
  className = linkClass,
}: {
  deployment: Deployment
  children: string
  className?: string
}) {
  const href = safeUrl(deployment.log_url)
  if (!href) return null
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className={className}>
      {children}
      <span className="sr-only"> (opens GitHub in a new tab)</span>
    </a>
  )
}

const clock = (iso: string, timeZone: string) =>
  new Intl.DateTimeFormat('en-GB', {
    timeZone,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).format(new Date(iso))

/**
 * "Your app" (E07.S4, audit T-04): where the team's app lives and whether the latest push made
 * it there. The address to copy and open, the state in one word (the same words everywhere on
 * the page), a failure as a tinted message saying what to do, and the deploy history.
 */
function Deployments({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  const deploys = useTeamDeployments(teamId, team !== undefined)
  if (!team) return null

  if (deploys.isPending) return <SectionSkeleton label="Loading your app's status…" lines={3} />
  if (deploys.isError) {
    if (deploys.error instanceof ApiError && deploys.error.status === 404) {
      return <p className="text-muted-foreground">Only the team's members can see its app.</p>
    }
    return (
      <Alert
        variant="destructive"
        role="alert"
        icon
        title="We couldn't load your app's status."
        action={
          <Button variant="outline" size="sm" onClick={() => void deploys.refetch()}>
            <RotateCwIcon aria-hidden="true" />
            Try again
          </Button>
        }
      >
        <p>{errorMessage(deploys.error)}</p>
      </Alert>
    )
  }

  const data = deploys.data
  const timeZone = team.event.timezone
  return (
    <div className="grid gap-6">
      <AppCard
        data={data}
        timeZone={timeZone}
        checkedAt={deploys.dataUpdatedAt}
        ended={eventHasEnded(team)}
      />
      {data.state === 'failed' && data.latest && <Failure data={data} latest={data.latest} />}
      <History data={data} timeZone={timeZone} />
    </div>
  )
}

function AppCard({
  data,
  timeZone,
  checkedAt,
  ended,
}: {
  data: TeamDeployments
  timeZone: string
  checkedAt: number
  ended: boolean
}) {
  const appUrl = safeUrl(data.app_url)
  const state = APP_STATE[data.state]
  const { live, latest } = data
  return (
    <div className="grid gap-4 rounded-lg border bg-card p-5">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <LiveStatus status={state.status} live>
          {state.label}
        </LiveStatus>
        {data.state === 'deploying' && latest && (
          <span className="text-sm text-muted-foreground">
            Commit <code className="font-mono">{latest.short_sha}</code>, started{' '}
            {formatWhen(latest.started_at, timeZone)}
          </span>
        )}
        {checkedAt > 0 && (
          <span className="ml-auto text-xs text-muted-foreground tabular-nums">
            Checked at {clock(new Date(checkedAt).toISOString(), timeZone)}
          </span>
        )}
      </div>

      {appUrl ? (
        <div className="grid gap-2">
          <p className="text-sm font-medium" id="app-address-label">
            Your team's web address
          </p>
          <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
            <CopyField
              value={appUrl}
              label="Your team's web address"
              copyLabel="Copy your app's address"
              copiedMessage="Address copied"
              className="sm:flex-1"
            />
            {live && (
              <a
                href={appUrl}
                target="_blank"
                rel="noopener noreferrer"
                className={buttonVariants({ variant: 'outline', className: 'max-sm:h-11' })}
              >
                Open your app
                <ExternalLinkIcon aria-hidden="true" />
                <span className="sr-only"> (opens in a new tab)</span>
              </a>
            )}
          </div>
          {!live &&
            (ended ? (
              <p className="text-sm text-muted-foreground">
                The event has ended, so nothing new goes live here. Your code is safe in your team's
                repository.
              </p>
            ) : (
              <p className="text-sm text-muted-foreground">
                Push a change to <code className="font-mono">main</code> and your app goes live here
                within a few minutes.
              </p>
            ))}
        </div>
      ) : (
        <p className="text-muted-foreground">
          PathCreators is setting up your team's web address. It appears here when it's ready.
        </p>
      )}
    </div>
  )
}

function Failure({ data, latest }: { data: TeamDeployments; latest: Deployment }) {
  const { live } = data
  return (
    <Alert variant="destructive" icon>
      <AlertTitle>
        The deploy of commit <code className="font-mono">{latest.short_sha}</code>{' '}
        {latest.status === 'stalled' ? 'stopped without finishing' : 'failed'}.
      </AlertTitle>
      <div className="col-start-2 grid gap-3">
        <p className="text-muted-foreground">
          {live
            ? `Your app still shows the last version that worked (commit ${live.short_sha}). `
            : ''}
          Open the run to see which step went wrong. You can paste its error into Claude and ask for
          help.
        </p>
        <div className="flex flex-wrap gap-2">
          <LogLink
            deployment={latest}
            className={buttonVariants({ variant: 'outline', size: 'sm' })}
          >
            See what happened
          </LogLink>
          <SectionLink
            to="app-logs"
            className={buttonVariants({ variant: 'ghost', size: 'sm', className: 'no-underline' })}
          >
            Read the error here
          </SectionLink>
        </div>
      </div>
    </Alert>
  )
}

function History({ data, timeZone }: { data: TeamDeployments; timeZone: string }) {
  if (data.recent.length === 0) {
    return (
      <EmptyState
        icon={<GitCommitHorizontalIcon />}
        headingLevel={3}
        title="No deploys yet"
        description="Every push to main deploys your app. Your deploys show here, newest first."
      />
    )
  }
  const items: TimelineItem[] = data.recent.map((d) => {
    const state = deployLabel(d, data.live?.id)
    return {
      id: d.id,
      tone: TONE[state.status],
      title: (
        <span className="flex flex-wrap items-center gap-2">
          <LiveStatus status={state.status} pulse={false}>
            {state.label}
          </LiveStatus>
          <code className="font-mono text-sm">{d.short_sha}</code>
          {d.message && <span className="min-w-0 truncate font-normal">{d.message}</span>}
        </span>
      ),
      description: (
        <span className="flex flex-wrap gap-x-3">
          {d.actor && <span>by {d.actor}</span>}
          <LogLink deployment={d}>Log</LogLink>
        </span>
      ),
      time: { dateTime: d.started_at, label: formatWhen(d.started_at, timeZone) },
    }
  })
  return (
    <div className="grid gap-3">
      <h3 className="type-h4">Recent deploys</h3>
      <Timeline items={items} label="Recent deploys" />
    </div>
  )
}

export const section: TeamPageSection = {
  id: 'deployments',
  title: 'Your app',
  linkLabel: 'Go to your app',
  order: 30,
  tab: 'build',
  Component: Deployments,
  visible: (team) => team.status === 'approved',
}
