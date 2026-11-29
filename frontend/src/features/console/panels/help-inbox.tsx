import { useQueryClient } from '@tanstack/react-query'
import { LifeBuoyIcon } from 'lucide-react'
import { useId, useState } from 'react'

import { Badge } from '../../../components/ui/badge'
import { Button } from '../../../components/ui/button'
import { EmptyState } from '../../../components/ui/empty-state'
import { FormField } from '../../../components/ui/form-field'
import { Label } from '../../../components/ui/label'
import { inputClasses } from '../../../components/ui/styles'
import { Textarea } from '../../../components/ui/textarea'
import {
  errorMessage,
  formatWhen,
  NOTE_MAX,
  STATUS,
  updateHelpRequest,
  useHelpDetail,
  useInbox,
  type HelpDetail,
  type HelpStatus,
  type HelpUpdate,
  type Inbox,
  type InboxItem,
} from '../../help/api'
import { useConsoleEvent } from '../layout/console-event'
import type { ConsolePanel } from '../registry'

type Filter = HelpStatus | 'all'

const FILTERS: { value: Filter; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'open', label: 'Open' },
  { value: 'in_progress', label: 'In progress' },
  { value: 'resolved', label: 'Resolved' },
]

/**
 * Console panel: the help inbox for the chosen event (E11.S2, TBX-04). The event's managers see
 * every request with its team context and doctor report, assign it to one of them, move it
 * through open, in progress and resolved, and leave a short note the member sees.
 */
export function HelpInboxPanel() {
  const { status, event, retry } = useConsoleEvent()
  if (status === 'loading') {
    return (
      <p role="status" className="text-sm text-muted-foreground">
        Loading your events…
      </p>
    )
  }
  if (status === 'error') {
    return (
      <div className="space-y-2">
        <p role="alert" className="text-sm">
          We couldn't load your events.
        </p>
        <Button variant="outline" size="sm" onClick={retry}>
          Try again
        </Button>
      </div>
    )
  }
  if (!event) {
    return (
      <p className="text-sm text-muted-foreground">
        You don't manage any events, so there are no help requests to show.
      </p>
    )
  }
  return <EventInbox key={event.id} eventId={event.id} timeZone={event.timezone} />
}

function EventInbox({ eventId, timeZone }: { eventId: string; timeZone: string }) {
  const [filter, setFilter] = useState<Filter>('all')
  const inbox = useInbox(eventId, filter)
  const counts = inbox.data?.counts

  return (
    <div className="space-y-4">
      <div role="group" aria-label="Show requests" className="flex flex-wrap gap-2">
        {FILTERS.map(({ value, label }) => {
          const count =
            counts &&
            (value === 'all'
              ? Object.values(counts).reduce((a, b) => a + b, 0)
              : (counts[value] ?? 0))
          return (
            <Button
              key={value}
              size="sm"
              variant={filter === value ? 'default' : 'outline'}
              aria-pressed={filter === value}
              onClick={() => {
                setFilter(value)
              }}
            >
              {label}
              {count !== undefined && ` (${String(count)})`}
            </Button>
          )
        })}
      </div>
      <InboxBody inbox={inbox} filter={filter} timeZone={timeZone} />
    </div>
  )
}

function InboxBody({
  inbox,
  filter,
  timeZone,
}: {
  inbox: ReturnType<typeof useInbox>
  filter: Filter
  timeZone: string
}) {
  if (inbox.isPending) {
    return (
      <p role="status" className="text-sm text-muted-foreground">
        Loading help requests…
      </p>
    )
  }
  if (inbox.isError) {
    return (
      <div className="space-y-2">
        <p role="alert" className="text-sm">
          We couldn't load the help requests. {errorMessage(inbox.error)}
        </p>
        <Button variant="outline" size="sm" onClick={() => void inbox.refetch()}>
          Try again
        </Button>
      </div>
    )
  }
  const data = inbox.data
  if (data.requests.length === 0) {
    return (
      <EmptyState
        icon={<LifeBuoyIcon />}
        title={filter === 'all' ? 'No help requests yet' : 'Nothing here'}
        description={
          filter === 'all'
            ? 'When a team presses Get help, or a builder runs creator doctor --send, the request shows up here and the event managers get an email.'
            : 'No request has this status right now.'
        }
      />
    )
  }
  return (
    <ul aria-label="Help requests" className="space-y-3">
      {data.requests.map((item) => (
        <RequestItem key={item.id} item={item} managers={data.managers} timeZone={timeZone} />
      ))}
    </ul>
  )
}

function RequestItem({
  item,
  managers,
  timeZone,
}: {
  item: InboxItem
  managers: Inbox['managers']
  timeZone: string
}) {
  const client = useQueryClient()
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [saved, setSaved] = useState<string | null>(null)
  const [showDetails, setShowDetails] = useState(false)
  const [note, setNote] = useState(item.note ?? '')
  const assignId = useId()
  const statusId = useId()
  const status = STATUS[item.status]
  const who = item.raised_by?.display_name ?? 'Someone who has since left'

  const change = async (update: HelpUpdate, done: string) => {
    setBusy(true)
    setProblem(null)
    setSaved(null)
    try {
      await updateHelpRequest(client, item.id, update)
      setSaved(done)
    } catch (error) {
      setProblem(errorMessage(error))
    } finally {
      setBusy(false)
    }
  }
  const noteChanged = note.trim() !== (item.note ?? '')
  const noteTooLong = note.length > NOTE_MAX

  return (
    <li className="space-y-3 rounded-md border p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="font-semibold break-all">{item.team_name}</h3>
          <Badge variant={status.variant}>{status.label}</Badge>
          {item.doctor && (
            <Badge variant={item.doctor.overall === 'fail' ? 'destructive' : 'secondary'}>
              {doctorLabel(item.doctor)}
            </Badge>
          )}
        </div>
        <span className="text-sm text-muted-foreground">
          {formatWhen(item.created_at, timeZone)}
        </span>
      </div>
      <p className="text-sm">
        <span className="font-medium">{who}</span>
        {item.source === 'creator' ? ' asked from Creator' : ' asked from the team page'}
        {item.message ? ':' : ', without a message.'}
      </p>
      {item.message && (
        <p className="rounded-md bg-muted p-2 text-sm break-words whitespace-pre-line">
          {item.message}
        </p>
      )}
      {item.redactions > 0 && (
        <p className="text-sm text-muted-foreground">
          {item.redactions === 1
            ? 'One thing that looked like a password or key was removed.'
            : `${String(item.redactions)} things that looked like passwords or keys were removed.`}
        </p>
      )}

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="grid gap-2">
          <Label htmlFor={assignId}>Assigned to</Label>
          <select
            id={assignId}
            className={`${inputClasses} h-10`}
            value={item.handled_by?.user_id ?? ''}
            disabled={busy}
            onChange={(e) => {
              const value = e.target.value || null
              void change(
                { handled_by_user_id: value },
                value ? 'Assigned. They get an email.' : 'Unassigned.',
              )
            }}
          >
            <option value="">Nobody yet</option>
            {managers.map((m) => (
              <option key={m.user_id} value={m.user_id}>
                {m.display_name}
              </option>
            ))}
          </select>
        </div>
        <div className="grid gap-2">
          <Label htmlFor={statusId}>Status</Label>
          <select
            id={statusId}
            className={`${inputClasses} h-10`}
            value={item.status}
            disabled={busy}
            onChange={(e) => {
              const value = e.target.value as HelpStatus
              void change(
                { status: value },
                value === 'resolved'
                  ? 'Resolved. The member gets an email.'
                  : `Status set to ${STATUS[value].label.toLowerCase()}.`,
              )
            }}
          >
            {(Object.keys(STATUS) as HelpStatus[]).map((value) => (
              <option key={value} value={value}>
                {STATUS[value].label}
              </option>
            ))}
          </select>
        </div>
      </div>

      <form
        className="space-y-2"
        onSubmit={(e) => {
          e.preventDefault()
          if (!noteTooLong) void change({ note: note.trim() }, 'Note saved.')
        }}
      >
        <FormField
          label="Note for the member"
          description="Short and plain: they see it on their team page, and in the email when it's resolved."
          error={noteTooLong ? `Keep it under ${String(NOTE_MAX)} characters.` : undefined}
        >
          <Textarea
            rows={2}
            value={note}
            onChange={(e) => {
              setNote(e.target.value)
            }}
          />
        </FormField>
        <Button
          type="submit"
          size="sm"
          variant="outline"
          disabled={busy || !noteChanged || noteTooLong}
        >
          Save note
        </Button>
      </form>

      {problem && (
        <p role="alert" className="text-sm font-medium text-destructive">
          {problem}
        </p>
      )}
      <p role="status" className="text-sm text-muted-foreground">
        {saved}
      </p>

      <Button
        size="sm"
        variant="ghost"
        aria-expanded={showDetails}
        onClick={() => {
          setShowDetails((v) => !v)
        }}
      >
        {showDetails ? 'Hide the team context' : 'Show the team context and doctor report'}
      </Button>
      {showDetails && <Details id={item.id} />}
    </li>
  )
}

function doctorLabel(doctor: NonNullable<InboxItem['doctor']>): string {
  if (doctor.failed > 0) return `Doctor: ${String(doctor.failed)} failed`
  if (doctor.warnings > 0) return `Doctor: ${String(doctor.warnings)} warning(s)`
  return 'Doctor: all OK'
}

const CHECK_MARK: Record<string, string> = {
  ok: 'OK',
  warn: 'Warning',
  fail: 'Failed',
  skip: 'Skipped',
}

function Details({ id }: { id: string }) {
  const detail = useHelpDetail(id, true)
  if (detail.isPending) {
    return (
      <p role="status" className="text-sm text-muted-foreground">
        Loading the details…
      </p>
    )
  }
  if (detail.isError) {
    return (
      <p role="alert" className="text-sm">
        We couldn't load the details. {errorMessage(detail.error)}
      </p>
    )
  }
  return <DetailView detail={detail.data} />
}

interface Context {
  team?: { status?: string; members?: number; builders?: number }
  event?: { status?: string }
  environment?: { state?: string; last_error?: string | null } | null
  repository?: { stage?: string; full_name?: string | null; last_error?: string | null }
  app?: { deployed?: boolean; url?: string | null }
}

function DetailView({ detail }: { detail: HelpDetail }) {
  const context = detail.team_context as Context
  const rows: [string, string][] = [
    [
      'Team',
      `${context.team?.status ?? 'unknown'}, ${String(context.team?.members ?? 0)} member(s), ${String(context.team?.builders ?? 0)} builder(s)`,
    ],
    ['Event', context.event?.status ?? 'unknown'],
    ['Hosting space', context.environment?.state ?? 'not set up yet'],
    [
      'Repository',
      [context.repository?.stage, context.repository?.full_name].filter(Boolean).join(', ') ||
        'unknown',
    ],
    ['App', context.app?.deployed ? (context.app.url ?? 'deployed') : 'not deployed yet'],
  ]
  const errors = [context.environment?.last_error, context.repository?.last_error].filter(
    (e): e is string => Boolean(e),
  )
  const report = detail.doctor_report as {
    creator_version?: string
    checks?: { id: string; title: string; status: string; message: string; fix?: string }[]
  } | null

  return (
    <div className="space-y-3 text-sm">
      <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1">
        {rows.map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="font-medium">{label}</dt>
            <dd className="break-words">{value.replaceAll('_', ' ')}</dd>
          </div>
        ))}
      </dl>
      {errors.map((e) => (
        <p key={e} className="break-words">
          <span className="font-medium">Last error:</span> {e}
        </p>
      ))}
      {report?.checks ? (
        <div className="space-y-1">
          <h4 className="font-medium">
            Doctor report{report.creator_version ? ` (Creator ${report.creator_version})` : ''}
          </h4>
          <ul aria-label="Doctor checks" className="space-y-1">
            {report.checks.map((c) => (
              <li key={c.id} className="rounded-md bg-muted p-2 break-words">
                <span className="font-medium">
                  {CHECK_MARK[c.status] ?? c.status}: {c.title || c.id}.
                </span>{' '}
                {c.message}
                {c.fix && <span className="block text-muted-foreground">Fix: {c.fix}</span>}
              </li>
            ))}
          </ul>
        </div>
      ) : (
        <p className="text-muted-foreground">No doctor report with this request.</p>
      )}
    </div>
  )
}

export const panel: ConsolePanel = {
  id: 'help-inbox',
  title: 'Help requests',
  order: 10,
  wide: true,
  Component: HelpInboxPanel,
}
