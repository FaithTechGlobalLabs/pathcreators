import { useQuery } from '@tanstack/react-query'

import type { Schemas } from '../../../api/client'
import { ApiError } from '../../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../../components/ui/alert'
import { Badge } from '../../../components/ui/badge'
import { Button } from '../../../components/ui/button'
import { errorMessage, useTeam } from '../../teams/api'
import { formatWhen } from '../../teams/format'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'

/** A failed deploy's output and the app's recent logs, as the API gives them to members
 * (E10.S2, HOST-05, GIT-09). Bounded and with secrets removed on the server. */
export type TeamDiagnostics = Schemas['TeamDiagnosticsOut']
export type LogBlock = Schemas['LogBlock']

/** The logs are read about every half minute; look again as often. */
const POLL_MS = 30_000

async function getDiagnostics(teamId: string): Promise<TeamDiagnostics> {
  const response = await fetch(`/api/team-context/teams/${encodeURIComponent(teamId)}`, {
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
  return (await response.json()) as TeamDiagnostics
}

function useDiagnostics(teamId: string, enabled: boolean) {
  return useQuery({
    queryKey: ['team-context', teamId] as const,
    queryFn: () => getDiagnostics(teamId),
    enabled: enabled && teamId !== '',
    refetchInterval: POLL_MS,
    retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 1,
  })
}

function Output({ label, text }: { label: string; text: string }) {
  return (
    <pre
      aria-label={label}
      tabIndex={0}
      className="max-h-80 overflow-auto rounded-md border bg-muted p-3 font-mono text-xs whitespace-pre-wrap break-all"
    >
      {text}
    </pre>
  )
}

function blockLabel(block: LogBlock): string {
  const kind = block.init ? 'Set-up step' : 'App'
  const when = block.previous ? ', before it restarted' : ''
  return `${kind} "${block.container}" in ${block.pod}${when}`
}

/**
 * What went wrong, in the team's own words from the cluster and GitHub: the end of a failed
 * deploy's log and the app's latest output. Claude reads the same through the PathCreators MCP
 * tools, so "why did my deploy fail?" in Claude Code gets the same answer.
 */
function AppLogs({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  const query = useDiagnostics(teamId, team !== undefined)
  if (!team) return null

  if (query.isPending) {
    return (
      <p role="status" className="text-muted-foreground">
        Loading your app's logs…
      </p>
    )
  }
  if (query.isError) {
    if (query.error instanceof ApiError && query.error.status === 404) {
      return <p className="text-muted-foreground">Only the team's members can see its logs.</p>
    }
    return (
      <Alert variant="destructive" role="alert">
        <AlertTitle>We couldn't load your app's logs.</AlertTitle>
        <AlertDescription>
          <p>{errorMessage(query.error)}</p>
          <div>
            <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
              Try again
            </Button>
          </div>
        </AlertDescription>
      </Alert>
    )
  }

  const data = query.data
  const timeZone = team.event.timezone
  const logs = data.app_logs
  const pods = logs.pods ?? []
  const blocks = logs.logs ?? []
  const failedSteps = data.build?.failed_steps ?? []
  const failed = data.latest?.status === 'failed'

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        Stuck? Ask Claude Code “Why did my deploy fail?” or “Why is my app crashing?”: it reads
        these same logs. Passwords and keys are removed before anything is shown here.
      </p>

      {failed && data.latest && (
        <div className="space-y-2">
          <h3 className="text-sm font-semibold">
            Why the deploy of commit <code>{data.latest.short_sha}</code> failed
          </h3>
          {data.build ? (
            <>
              {failedSteps.length > 0 && (
                <p className="text-sm">
                  The step that failed: <strong>{failedSteps.join(', ')}</strong>
                  {data.build.truncated ? ' (the end of its log)' : ''}
                </p>
              )}
              <Output label="The end of the failed deploy's log" text={data.build.text} />
            </>
          ) : data.build_error ? (
            <p className="text-sm text-muted-foreground">{data.build_error}</p>
          ) : (
            <p role="status" className="text-sm text-muted-foreground">
              Fetching the deploy's log from GitHub. It appears here within a minute.
            </p>
          )}
        </div>
      )}

      <div className="space-y-2">
        <h3 className="text-sm font-semibold">What your app printed recently</h3>
        {logs.collected_at ? (
          <p className="text-sm text-muted-foreground">
            Read {formatWhen(logs.collected_at, timeZone)}.
          </p>
        ) : (
          <p className="text-sm text-muted-foreground">
            Your app's logs appear here within a minute of it starting.
          </p>
        )}
        {logs.error && <p className="text-sm text-muted-foreground">{logs.error}</p>}
        {pods.length > 0 && (
          <ul className="flex flex-wrap gap-2" aria-label="Your app's copies">
            {pods.map((pod) => (
              <li key={pod.pod}>
                <Badge variant={pod.ready ? 'success' : 'destructive'}>
                  {pod.ready ? 'Running' : (pod.reason ?? 'Not ready')}
                  {pod.restarts > 0 ? ` · restarted ${String(pod.restarts)}×` : ''}
                </Badge>
              </li>
            ))}
          </ul>
        )}
        {blocks.map((block) => (
          <div
            key={`${block.pod}/${block.container}/${String(block.previous)}`}
            className="space-y-1"
          >
            <p className="text-sm font-medium">{blockLabel(block)}</p>
            <Output label={blockLabel(block)} text={block.text} />
          </div>
        ))}
        {logs.collected_at && blocks.length === 0 && !logs.error && (
          <p className="text-sm text-muted-foreground">Your app hasn't printed anything lately.</p>
        )}
      </div>
    </div>
  )
}

export const section: TeamPageSection = {
  id: 'app-logs',
  title: 'App logs and errors',
  linkLabel: 'Go to your app logs and errors',
  // "Get help": where a stuck team looks, first in that group. (The "build" group's sections
  // are pinned by the shell's arrange test, fe-team-page-shell.)
  order: 5,
  group: 'help',
  Component: AppLogs,
  visible: (team) => team.status === 'approved',
}
