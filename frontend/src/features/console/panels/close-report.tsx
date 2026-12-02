import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import type { Schemas } from '../../../api/client'
import { ApiError, sendJson } from '../../../app/auth/session'
import { ClipboardCheckIcon, DownloadIcon } from 'lucide-react'

import { Badge } from '../../../components/ui/badge'
import { Button } from '../../../components/ui/button'
import { EmptyState } from '../../../components/ui/empty-state'
import { Stat } from '../../../components/ui/stat'
import { useChosenEvent } from '../layout/console-event'
import { SectionError, SectionSkeleton } from '../layout/_states'
import type { ConsolePanel } from '../registry'

/** The close report (E13.S2, CLS-02): every team's repository, app and database outcome. */
export type CloseReport = Schemas['CloseReportOut']
type Row = CloseReport['teams'][number]

export const REPORT_POLL_MS = 30_000

function reportPath(eventId: string): string {
  return `/api/team-close/events/${encodeURIComponent(eventId)}/report`
}

async function getReport(eventId: string): Promise<CloseReport> {
  const response = await fetch(reportPath(eventId), {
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
  return (await response.json()) as CloseReport
}

const REPO: Record<Row['repository'], string> = {
  open: 'Not closed yet',
  none: 'No repository',
  archiving: 'Being made read-only',
  archived: 'Read-only, offer open',
  transfer_requested: 'Moving to the leader',
  transferred: 'Moved to the leader',
  kept: 'Kept read-only',
  missing: 'Missing from the org',
  failed: 'Failed',
}
const APP: Record<Row['app'], string> = {
  open: 'Not closed yet',
  none: 'No app',
  live: 'Still online',
  removed: 'Removed',
  failed: 'Failed',
}
const DB: Record<Row['database'], string> = {
  open: 'Not closed yet',
  none: 'No database',
  copying: 'Being copied',
  ready: 'Copy offered',
  deleted: 'Deleted',
  failed: 'Failed',
}

function EventReport({ eventId }: { eventId: string }) {
  const client = useQueryClient()
  const [busy, setBusy] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const report = useQuery({
    queryKey: ['team-close', 'report', eventId],
    queryFn: () => getReport(eventId),
    refetchInterval: REPORT_POLL_MS,
  })
  if (report.isPending) return <SectionSkeleton label="Loading the close report" variant="cards" />
  if (report.isError) {
    return (
      <SectionError
        title="We couldn't load the close report."
        onRetry={() => void report.refetch()}
      >
        Try again in a minute.
      </SectionError>
    )
  }
  const data = report.data
  if (!data.closed && data.teams.length === 0) {
    return (
      <EmptyState
        icon={<ClipboardCheckIcon />}
        headingLevel={2}
        title="Nothing to close out yet"
        description="The close report fills in once the event closes: what happened to each team's repository, app and database."
      />
    )
  }

  async function cancelMove(teamId: string) {
    setBusy(`${teamId}:cancel`)
    setProblem(null)
    try {
      await sendJson(
        client,
        'POST',
        `/api/team-close/teams/${encodeURIComponent(teamId)}/transfer/cancel`,
        undefined,
        { updateSession: false },
      )
      await client.invalidateQueries({ queryKey: ['team-close', 'report', eventId] })
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : 'That didn’t go through.')
    } finally {
      setBusy(null)
    }
  }

  async function retry(teamId: string, step: string) {
    setBusy(`${teamId}:${step}`)
    setProblem(null)
    try {
      const fresh = await sendJson<CloseReport>(
        client,
        'POST',
        `/api/team-close/events/${encodeURIComponent(eventId)}/teams/${encodeURIComponent(teamId)}/steps/${encodeURIComponent(step)}/retry`,
        undefined,
        { updateSession: false },
      )
      client.setQueryData(['team-close', 'report', eventId], fresh)
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : 'That retry didn’t go through.')
    } finally {
      setBusy(null)
    }
  }

  const s = data.summary
  return (
    <div className="grid gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Badge variant={data.clean ? 'success' : 'destructive'}>
          {data.clean ? 'No failures' : `${String(s.failed)} with failures`}
        </Badge>
        <Button asChild variant="outline" size="sm">
          <a href={`${reportPath(eventId)}.csv`} download>
            <DownloadIcon aria-hidden="true" />
            Export as CSV
          </a>
        </Button>
      </div>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Teams finished" value={s.finished} hint={`of ${String(s.teams)}`} />
        <Stat label="Repositories moved" value={s.repositories_transferred} />
        <Stat label="Apps removed" value={s.apps_removed} />
        <Stat label="Databases deleted" value={s.databases_deleted} />
      </div>
      {problem && (
        <p role="alert" className="text-sm">
          {problem}
        </p>
      )}
      <div
        role="region"
        aria-label="Close report, by team"
        tabIndex={0}
        className="overflow-x-auto rounded-lg border bg-surface focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-hidden"
      >
        <table className="w-full min-w-xl text-left text-sm [&_td]:px-3 [&_th]:px-3">
          <caption className="sr-only">What happened to each team's work after the event</caption>
          <thead>
            <tr className="text-xs text-muted-foreground [&>th]:h-10 [&>th]:font-medium">
              <th scope="col">Team</th>
              <th scope="col">Repository</th>
              <th scope="col">App</th>
              <th scope="col">Database</th>
              <th scope="col">Problems</th>
            </tr>
          </thead>
          <tbody>
            {data.teams.map((row) => (
              <tr key={row.team_id} className="border-t align-top [&>*]:py-3">
                <th scope="row" className="font-medium break-all">
                  {row.team_name}
                </th>
                <td>
                  {REPO[row.repository]}
                  {row.transferred_to ? ` (${row.transferred_to})` : ''}
                  {row.transfer_notice_until && (
                    <div className="mt-1 space-y-1">
                      <p className="text-xs">
                        Moves on {new Date(row.transfer_notice_until).toLocaleString('en-GB')}{' '}
                        unless cancelled
                      </p>
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={busy !== null}
                        aria-label={`Cancel the move of ${row.team_name}'s repository`}
                        onClick={() => void cancelMove(row.team_id)}
                      >
                        {busy === `${row.team_id}:cancel` ? 'Cancelling…' : 'Cancel the move'}
                      </Button>
                    </div>
                  )}
                </td>
                <td>{APP[row.app]}</td>
                <td>{DB[row.database]}</td>
                <td>
                  {row.errors.length === 0 ? (
                    <span className="text-muted-foreground">None</span>
                  ) : (
                    <ul className="space-y-2">
                      {row.steps
                        .filter((step) => step.state === 'failed')
                        .map((step) => (
                          <li key={step.step} className="space-y-1">
                            <p className="break-words">
                              <span className="font-medium">{step.title}:</span> {step.last_error}
                            </p>
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={busy !== null}
                              aria-label={`Retry “${step.title}” for ${row.team_name}`}
                              onClick={() => void retry(row.team_id, step.step)}
                            >
                              {busy === `${row.team_id}:${step.step}` ? 'Retrying…' : 'Retry'}
                            </Button>
                          </li>
                        ))}
                    </ul>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

/** Console section: the close report for the event chosen in the page header. */
export function CloseReportPanel() {
  const event = useChosenEvent()
  return <EventReport eventId={event.id} />
}

export const panel: ConsolePanel = {
  id: 'close-report',
  title: 'Close report',
  order: 0,
  section: 'close-out',
  Component: CloseReportPanel,
}
