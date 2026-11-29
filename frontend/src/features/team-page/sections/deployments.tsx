import { useQuery } from '@tanstack/react-query'
import { ExternalLinkIcon } from 'lucide-react'

import type { Schemas } from '../../../api/client'
import { ApiError } from '../../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../../components/ui/alert'
import { Badge } from '../../../components/ui/badge'
import { Button } from '../../../components/ui/button'
import { buttonVariants } from '../../../components/ui/button-variants'
import { errorMessage, useTeam } from '../../teams/api'
import { formatWhen, linkClass } from '../../teams/format'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'

/** The team's web address and its deploys, as the API tells its members (E07.S4, GIT-07, HOST-02). */
export type TeamDeployments = Schemas['TeamDeploymentsOut']
export type Deployment = Schemas['DeploymentOut']

/** How often the section looks again while a deploy runs, and otherwise. */
const DEPLOYING_POLL_MS = 5_000
const IDLE_POLL_MS = 30_000

type BadgeVariant = 'outline' | 'info' | 'success' | 'destructive'

const HEADLINE: Record<TeamDeployments['state'], { label: string; variant: BadgeVariant }> = {
  no_address: { label: 'Getting your web address ready', variant: 'outline' },
  never_deployed: { label: 'Not live yet', variant: 'outline' },
  deploying: { label: 'Deploying…', variant: 'info' },
  live: { label: 'Live', variant: 'success' },
  failed: { label: 'Last deploy failed', variant: 'destructive' },
}

const STATUS: Record<Deployment['status'], { label: string; variant: BadgeVariant }> = {
  in_progress: { label: 'Deploying', variant: 'info' },
  succeeded: { label: 'Live', variant: 'success' },
  failed: { label: 'Failed', variant: 'destructive' },
  stalled: { label: 'Stopped', variant: 'destructive' },
}

/** Only ever link to an https address (the team's app, the GitHub run). */
function safeUrl(value: string | null | undefined): string | null {
  if (!value) return null
  try {
    const url = new URL(value)
    return url.protocol === 'https:' ? url.href : null
  } catch {
    return null
  }
}

async function getDeployments(teamId: string): Promise<TeamDeployments> {
  const response = await fetch(`/api/deployments/teams/${encodeURIComponent(teamId)}`, {
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) {
    let code = `http_${String(response.status)}`
    let message = `Request failed with status ${String(response.status)}`
    try {
      const body = (await response.json()) as { detail?: { code?: string; message?: string } }
      code = body.detail?.code ?? code
      message = body.detail?.message ?? message
    } catch {
      // Not JSON: keep the status.
    }
    throw new ApiError(response.status, code, message, {})
  }
  return (await response.json()) as TeamDeployments
}

function useTeamDeployments(teamId: string, enabled: boolean) {
  return useQuery({
    queryKey: ['deployments', teamId] as const,
    queryFn: () => getDeployments(teamId),
    enabled: enabled && teamId !== '',
    refetchInterval: (query) =>
      query.state.data?.state === 'deploying' ? DEPLOYING_POLL_MS : IDLE_POLL_MS,
    retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 1,
  })
}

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

/**
 * Where the team's app lives and whether the latest push made it there (E07.S4). Every push to
 * `main` deploys; this shows it go from Deploying to Live, with the address to open.
 */
function Deployments({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  const deploys = useTeamDeployments(teamId, team !== undefined)
  if (!team) return null

  if (deploys.isPending) {
    return (
      <p role="status" className="text-muted-foreground">
        Loading your app's status…
      </p>
    )
  }
  if (deploys.isError) {
    if (deploys.error instanceof ApiError && deploys.error.status === 404) {
      return <p className="text-muted-foreground">Only the team's members can see its app.</p>
    }
    return (
      <Alert variant="destructive" role="alert">
        <AlertTitle>We couldn't load your app's status.</AlertTitle>
        <AlertDescription>
          <p>{errorMessage(deploys.error)}</p>
          <div>
            <Button variant="outline" size="sm" onClick={() => void deploys.refetch()}>
              Try again
            </Button>
          </div>
        </AlertDescription>
      </Alert>
    )
  }

  const data = deploys.data
  const timeZone = team.event.timezone
  const appUrl = safeUrl(data.app_url)
  const headline = HEADLINE[data.state]
  const { live, latest } = data

  return (
    <div className="space-y-4">
      <div role="status" aria-live="polite" className="flex flex-wrap items-center gap-2">
        <Badge variant={headline.variant}>{headline.label}</Badge>
        {data.state === 'deploying' && latest && (
          <span className="text-sm text-muted-foreground">
            Commit <code>{latest.short_sha}</code>, started{' '}
            {formatWhen(latest.started_at, timeZone)}
          </span>
        )}
      </div>

      {appUrl ? (
        <div className="space-y-2">
          <p>
            Your team's web address is <span className="font-medium break-all">{appUrl}</span>
          </p>
          {live ? (
            <a
              href={appUrl}
              target="_blank"
              rel="noopener noreferrer"
              className={buttonVariants({ variant: 'outline' })}
            >
              Open your app
              <ExternalLinkIcon aria-hidden="true" />
              <span className="sr-only"> (opens in a new tab)</span>
            </a>
          ) : (
            <p className="text-muted-foreground">
              Push a change to <code>main</code> and your app goes live here within a few minutes.
            </p>
          )}
        </div>
      ) : (
        <p className="text-muted-foreground">
          PathCreators is setting up your team's web address. It appears here when it's ready.
        </p>
      )}

      {data.state === 'failed' && latest && (
        <Alert variant="destructive">
          <AlertTitle>
            The deploy of commit <code>{latest.short_sha}</code>{' '}
            {latest.status === 'stalled' ? 'stopped without finishing' : 'failed'}.
          </AlertTitle>
          <AlertDescription>
            <p>
              {live
                ? `Your app still shows the last version that worked (commit ${live.short_sha}). `
                : ''}
              Open the run to see which step went wrong. You can paste its error into Claude and ask
              for help.
            </p>
            <div>
              {/* A button, not a text link: link colours don't read on the alert's fill. */}
              <LogLink
                deployment={latest}
                className={buttonVariants({ variant: 'outline', size: 'sm' })}
              >
                See what happened
              </LogLink>
            </div>
          </AlertDescription>
        </Alert>
      )}

      {data.recent.length > 0 && (
        <div className="space-y-2">
          <h3 className="text-sm font-semibold">Recent deploys</h3>
          <ul className="divide-y rounded-lg border">
            {data.recent.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2">
                <Badge variant={STATUS[d.status].variant}>{STATUS[d.status].label}</Badge>
                <code className="text-sm">{d.short_sha}</code>
                <span className="text-sm text-muted-foreground">
                  {formatWhen(d.started_at, timeZone)}
                  {d.actor ? ` · ${d.actor}` : ''}
                  {d.message ? ` · ${d.message}` : ''}
                </span>
                <span className="ml-auto text-sm">
                  <LogLink deployment={d}>Log</LogLink>
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

export const section: TeamPageSection = {
  id: 'deployments',
  title: 'Your app',
  linkLabel: 'Go to your app',
  order: 40,
  group: 'build',
  Component: Deployments,
  visible: (team) => team.status === 'approved',
}
