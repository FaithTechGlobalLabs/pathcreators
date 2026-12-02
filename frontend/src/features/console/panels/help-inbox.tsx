import { useQueryClient } from '@tanstack/react-query'
import { CheckIcon, ChevronDownIcon, LifeBuoyIcon, UserCheckIcon } from 'lucide-react'
import { useId, useState } from 'react'
import { useSearchParams } from 'react-router'

import { useCurrentUser } from '../../../app/auth/session'
import { cn } from '../../../components/cn'
import { Avatar } from '../../../components/ui/avatar'
import { Badge } from '../../../components/ui/badge'
import { Button } from '../../../components/ui/button'
import { EmptyState } from '../../../components/ui/empty-state'
import { FormField } from '../../../components/ui/form-field'
import { Label } from '../../../components/ui/label'
import { SegmentedControl } from '../../../components/ui/segmented-control'
import { Select } from '../../../components/ui/select'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '../../../components/ui/sheet'
import { SkeletonText } from '../../../components/ui/skeleton'
import { LiveStatus, type Status } from '../../../components/ui/status-dot'
import { focusRing, inputClasses } from '../../../components/ui/styles'
import { Textarea } from '../../../components/ui/textarea'
import { toast } from '../../../components/ui/toast'
import { useMediaQuery } from '../../../components/ui/use-media-query'
import {
  errorMessage,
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
import { useChosenEvent } from '../layout/console-event'
import { RelativeTime } from '../layout/_relative-time'
import { SectionError, SectionSkeleton } from '../layout/_states'
import type { ConsolePanel } from '../registry'

type Filter = HelpStatus | 'all'

const FILTERS: { value: Filter; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'open', label: 'Open' },
  { value: 'in_progress', label: 'In progress' },
  { value: 'resolved', label: 'Resolved' },
]

const STATUS_DOT: Record<HelpStatus, Status> = {
  open: 'warning',
  in_progress: 'running',
  resolved: 'success',
}

/** `?request=<id>`: the request open in the detail pane, so a link opens it. */
const REQUEST_PARAM = 'request'

/**
 * Console section "Help" (E11.S2, TBX-04; C-08): the help inbox for the chosen event, as a
 * queue beside a conversation. The list shows each request's team, first line, age and who has
 * it; the detail pane shows the message, the team context and doctor report, "Assign to me",
 * "Resolve", and a short note the member sees. On a phone the detail opens over the list.
 */
export function HelpInboxPanel() {
  const event = useChosenEvent()
  return <EventInbox eventId={event.id} timeZone={event.timezone} />
}

function EventInbox({ eventId, timeZone }: { eventId: string; timeZone: string }) {
  const [filter, setFilter] = useState<Filter>('all')
  const inbox = useInbox(eventId, filter)
  const counts = inbox.data?.counts
  const total = counts ? Object.values(counts).reduce((a, b) => a + b, 0) : undefined
  const wide = useMediaQuery('(min-width: 40rem)')
  const countOf = (value: Filter) =>
    value === 'all' ? total : counts ? (counts[value] ?? 0) : undefined

  return (
    <div className="grid min-w-0 gap-4">
      {wide ? (
        <SegmentedControl<Filter>
          label="Show requests"
          value={filter}
          onValueChange={setFilter}
          options={FILTERS.map(({ value, label }) => ({
            value,
            label,
            count: countOf(value),
          }))}
        />
      ) : (
        // Four filters with counts don't fit a phone side by side: a list to pick from (#38).
        <FormField label="Show requests">
          <Select
            value={filter}
            onChange={(e) => {
              setFilter(e.target.value as Filter)
            }}
          >
            {FILTERS.map(({ value, label }) => {
              const count = countOf(value)
              return (
                <option key={value} value={value}>
                  {count === undefined ? label : `${label} (${String(count)})`}
                </option>
              )
            })}
          </Select>
        </FormField>
      )}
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
  const [params, setParams] = useSearchParams()
  const wide = useMediaQuery('(min-width: 64rem)')
  if (inbox.isPending) return <SectionSkeleton label="Loading help requests" variant="split" />
  if (inbox.isError) {
    return (
      <SectionError
        title="We couldn't load the help requests."
        onRetry={() => void inbox.refetch()}
      >
        {errorMessage(inbox.error)}
      </SectionError>
    )
  }
  const data = inbox.data
  if (data.requests.length === 0) {
    return (
      <EmptyState
        icon={<LifeBuoyIcon />}
        headingLevel={2}
        title={filter === 'all' ? 'No help requests yet' : 'Nothing here'}
        description={
          filter === 'all'
            ? 'When a team presses Get help, or a builder runs creator doctor --send, the request shows up here and the organisers get an email.'
            : 'No request has this status right now.'
        }
      />
    )
  }
  const chosenId = params.get(REQUEST_PARAM)
  const chosen =
    data.requests.find((r) => r.id === chosenId) ?? (wide ? data.requests[0] : undefined)
  const choose = (id: string | null) => {
    setParams(
      (current) => {
        const next = new URLSearchParams(current)
        if (id) next.set(REQUEST_PARAM, id)
        else next.delete(REQUEST_PARAM)
        return next
      },
      { preventScrollReset: true },
    )
  }

  const list = (
    <ul
      aria-label="Help requests"
      className="grid content-start divide-y overflow-hidden rounded-lg border bg-card"
    >
      {data.requests.map((item) => (
        <QueueItem
          key={item.id}
          item={item}
          timeZone={timeZone}
          selected={item.id === chosen?.id}
          onSelect={() => {
            choose(item.id)
          }}
        />
      ))}
    </ul>
  )

  if (!wide) {
    return (
      <>
        {list}
        <Sheet
          open={chosen !== undefined}
          onOpenChange={(open) => {
            if (!open) choose(null)
          }}
        >
          {chosen && (
            <SheetContent size="xl" closeLabel="Close the request">
              <SheetHeader>
                <SheetTitle>{chosen.team_name}</SheetTitle>
                <SheetDescription>Help request</SheetDescription>
              </SheetHeader>
              <div className="min-w-0 overflow-x-hidden overflow-y-auto px-5 py-4">
                <RequestDetail
                  key={chosen.id}
                  item={chosen}
                  managers={data.managers}
                  timeZone={timeZone}
                  headingLevel={3}
                />
              </div>
            </SheetContent>
          )}
        </Sheet>
      </>
    )
  }
  return (
    <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
      {list}
      {chosen && (
        <section
          aria-label={`Help request from ${chosen.team_name}`}
          className="rounded-lg border bg-card p-card"
        >
          <RequestDetail
            key={chosen.id}
            item={chosen}
            managers={data.managers}
            timeZone={timeZone}
            headingLevel={2}
          />
        </section>
      )}
    </div>
  )
}

function firstLine(item: InboxItem): string {
  return (
    item.message
      ?.split('\n')
      .find((l) => l.trim())
      ?.trim() ?? 'No message'
  )
}

function QueueItem({
  item,
  timeZone,
  selected,
  onSelect,
}: {
  item: InboxItem
  timeZone: string
  selected: boolean
  onSelect: () => void
}) {
  const who = item.raised_by?.display_name ?? 'Someone who has since left'
  return (
    <li>
      <button
        type="button"
        aria-current={selected ? 'true' : undefined}
        onClick={onSelect}
        className={cn(
          'grid w-full cursor-pointer gap-1 px-4 py-3 text-left transition-colors hover:bg-hover',
          'aria-[current=true]:bg-hover aria-[current=true]:shadow-[inset_3px_0_0_var(--color-primary)]',
          focusRing,
          'focus-visible:ring-inset focus-visible:ring-offset-0',
        )}
      >
        <span className="flex items-center justify-between gap-2">
          <span className="flex min-w-0 items-center gap-2">
            <LiveStatus status={STATUS_DOT[item.status]} className="shrink-0">
              {STATUS[item.status].label}
            </LiveStatus>
            <span className="truncate font-medium text-foreground">{item.team_name}</span>
          </span>
          <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
            <RelativeTime iso={item.created_at} timeZone={timeZone} />
          </span>
        </span>
        <span className="line-clamp-2 text-sm text-muted-foreground">
          {who}: {firstLine(item)}
        </span>
        {item.handled_by && (
          <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <Avatar name={item.handled_by.display_name} size="xs" />
            {item.handled_by.display_name} has it
          </span>
        )}
      </button>
    </li>
  )
}

function RequestDetail({
  item,
  managers,
  timeZone,
  headingLevel,
}: {
  item: InboxItem
  managers: Inbox['managers']
  timeZone: string
  headingLevel: 2 | 3
}) {
  const client = useQueryClient()
  const me = useCurrentUser()
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [saved, setSaved] = useState<string | null>(null)
  const [showDetails, setShowDetails] = useState(false)
  const [note, setNote] = useState(item.note ?? '')
  const assignId = useId()
  const statusId = useId()
  const detailsId = useId()
  const who = item.raised_by?.display_name ?? 'Someone who has since left'
  const Heading = `h${String(headingLevel)}` as 'h2' | 'h3'
  const canTakeIt =
    me !== null && item.handled_by?.user_id !== me.id && managers.some((m) => m.user_id === me.id)

  const change = async (update: HelpUpdate, done: string) => {
    setBusy(true)
    setProblem(null)
    setSaved(null)
    try {
      await updateHelpRequest(client, item.id, update)
      setSaved(done)
      toast.success(done)
    } catch (error) {
      setProblem(errorMessage(error))
    } finally {
      setBusy(false)
    }
  }
  const noteChanged = note.trim() !== (item.note ?? '')
  const noteTooLong = note.length > NOTE_MAX

  return (
    // One column that never grows past the panel: a long label or address wraps instead of
    // pushing the request off the right edge of a phone.
    <div className="grid grid-cols-[minmax(0,1fr)] gap-5">
      <div className="grid gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Heading className="type-h3 break-all">{item.team_name}</Heading>
          <LiveStatus status={STATUS_DOT[item.status]}>{STATUS[item.status].label}</LiveStatus>
          {item.doctor && (
            <Badge variant={item.doctor.overall === 'fail' ? 'destructive' : 'neutral'}>
              {doctorLabel(item.doctor)}
            </Badge>
          )}
        </div>
        <p className="flex flex-wrap items-center gap-2 text-sm">
          <Avatar name={who} size="xs" />
          <span>
            <span className="font-medium">{who}</span>
            {item.source === 'creator' ? ' asked from Creator' : ' asked from the team page'}
            {item.message ? ':' : ', without a message.'}
          </span>
          <span className="text-muted-foreground">
            <RelativeTime iso={item.created_at} timeZone={timeZone} />
          </span>
        </p>
      </div>
      {item.message && (
        <blockquote className="rounded-lg border-l-2 border-border-strong bg-subtle p-3 text-sm break-words whitespace-pre-line">
          {item.message}
        </blockquote>
      )}
      {item.redactions > 0 && (
        <p className="text-sm text-muted-foreground">
          {item.redactions === 1
            ? 'One thing that looked like a password or key was removed.'
            : `${String(item.redactions)} things that looked like passwords or keys were removed.`}
        </p>
      )}

      <div className="flex flex-wrap gap-2">
        {canTakeIt && item.status !== 'resolved' && (
          <Button
            disabled={busy}
            onClick={() => {
              void change(
                {
                  handled_by_user_id: me.id,
                  ...(item.status === 'open' ? { status: 'in_progress' as const } : {}),
                },
                'Assigned to you.',
              )
            }}
          >
            <UserCheckIcon aria-hidden="true" />
            Assign to me
          </Button>
        )}
        {item.status !== 'resolved' && (
          <Button
            variant={canTakeIt ? 'outline' : 'default'}
            disabled={busy}
            onClick={() => {
              void change({ status: 'resolved' }, 'Resolved. The member gets an email.')
            }}
          >
            <CheckIcon aria-hidden="true" />
            Resolve
          </Button>
        )}
      </div>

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
        className="grid gap-2"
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
            rows={3}
            value={note}
            onChange={(e) => {
              setNote(e.target.value)
            }}
          />
        </FormField>
        <div>
          <Button
            type="submit"
            size="sm"
            variant="outline"
            disabled={busy || !noteChanged || noteTooLong}
          >
            Save note
          </Button>
        </div>
      </form>

      {problem && (
        <p role="alert" className="text-sm font-medium text-destructive">
          {problem}
        </p>
      )}
      <p role="status" className="sr-only">
        {saved}
      </p>

      <div className="border-t pt-4">
        <Button
          size="sm"
          variant="ghost"
          className="h-auto min-h-9 py-1.5 text-left whitespace-normal"
          aria-expanded={showDetails}
          aria-controls={detailsId}
          onClick={() => {
            setShowDetails((v) => !v)
          }}
        >
          <ChevronDownIcon
            aria-hidden="true"
            className={cn('transition-transform', showDetails && 'rotate-180')}
          />
          {showDetails ? 'Hide the team context' : 'Show the team context and doctor report'}
        </Button>
        <div id={detailsId} className="mt-3">
          {showDetails && <Details id={item.id} />}
        </div>
      </div>
    </div>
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
      <div aria-busy="true">
        <p role="status" className="sr-only">
          Loading the details…
        </p>
        <SkeletonText lines={4} />
      </div>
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
    <div className="grid gap-3 text-sm">
      <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-4 gap-y-1">
        {rows.map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="min-w-0 [overflow-wrap:anywhere]">{value.replaceAll('_', ' ')}</dd>
          </div>
        ))}
      </dl>
      {errors.map((e) => (
        <p key={e} className="break-words">
          <span className="font-medium">Last error:</span> {e}
        </p>
      ))}
      {report?.checks ? (
        <div className="grid gap-1">
          <p className="font-medium">
            Doctor report{report.creator_version ? ` (Creator ${report.creator_version})` : ''}
          </p>
          <ul aria-label="Doctor checks" className="grid gap-1">
            {report.checks.map((c) => (
              <li key={c.id} className="rounded-md bg-subtle p-2 break-words">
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
  order: 0,
  section: 'help',
  Component: HelpInboxPanel,
}
