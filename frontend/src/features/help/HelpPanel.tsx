import { useQueryClient } from '@tanstack/react-query'
import { CheckIcon, InboxIcon, SendIcon, UserRoundIcon } from 'lucide-react'
import { useState, type SyntheticEvent } from 'react'

import { Alert } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { CodeBlock } from '../../components/ui/code-block'
import { FormField } from '../../components/ui/form-field'
import { SkeletonText } from '../../components/ui/skeleton'
import { LiveStatus, type Status } from '../../components/ui/status-dot'
import { Textarea } from '../../components/ui/textarea'
import { Timeline, type TimelineItem } from '../../components/ui/timeline'
import { toast } from '../../components/ui/toast'
import {
  askForHelp,
  errorMessage,
  formatWhen,
  MESSAGE_MAX,
  STATUS,
  statusSentence,
  useMyHelpRequests,
} from './api'
import { sortRequests, useTeamHelpRequests, type TeamHelpRequest } from './team'

/** A request on the team's list; for your own, what was removed from your message. */
type ListedRequest = TeamHelpRequest & { redactions: number }

const STATUS_DOT: Record<TeamHelpRequest['status'], Status> = {
  open: 'warning',
  in_progress: 'running',
  resolved: 'success',
}

/**
 * **Get help** (E11.S2, TBX-04): a member asks the event's organisers for help, and follows
 * the team's requests (audit T-06): their own in full, a teammate's by who asked and where it
 * is. Used in the team page's help drawer (from the header) and its Help tab. The
 * server adds the team's setup (hosting space, repository, app) to the request; `creator
 * doctor --send` adds the computer's check results.
 */
export function HelpPanel({
  teamId,
  timeZone,
  onSent,
}: {
  teamId: string
  timeZone: string
  /** Called after a request is sent (the drawer stays open to show it). */
  onSent?: () => void
}) {
  const requests = useTeamHelpRequests(teamId, true)
  // Your own requests: whether you can ask again now, and what was removed from your words.
  const mine = useMyHelpRequests(teamId, true)
  const client = useQueryClient()
  const [message, setMessage] = useState('')
  const [sending, setSending] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [sent, setSent] = useState(false)

  const canAsk = mine.data?.can_ask ?? true
  const tooLong = message.length > MESSAGE_MAX

  const submit = async (event: SyntheticEvent) => {
    event.preventDefault()
    if (tooLong) return
    setSending(true)
    setProblem(null)
    setSent(false)
    try {
      await askForHelp(client, teamId, message)
      setMessage('')
      setSent(true)
      toast.success('Sent to the organisers')
      onSent?.()
    } catch (error) {
      setProblem(errorMessage(error))
    } finally {
      setSending(false)
    }
  }

  const redacted = new Map((mine.data?.requests ?? []).map((r) => [r.id, r.redactions]))
  const list: ListedRequest[] = requests.data
    ? sortRequests(requests.data.requests).map((r) => ({
        ...r,
        redactions: r.mine ? (redacted.get(r.id) ?? 0) : 0,
      }))
    : []

  return (
    // One column that never grows past the drawer on a phone (a long address wraps).
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
      <div>
        <p className="text-[0.9375rem] leading-6">
          Stuck? Ask your event's organisers. They see your message and how your team's setup is
          doing (hosting space, repository and app), so you don't have to explain it all.
        </p>
      </div>

      {sent && (
        <Alert variant="success" icon title="Sent. Your event's organisers have your request.">
          <p className="col-start-2 text-muted-foreground">
            You'll see below when someone picks it up.
          </p>
        </Alert>
      )}

      {!canAsk ? (
        <Alert variant="warning" icon>
          <p className="col-start-2">
            You've sent several requests in a short time, and the organisers have them all. Find an
            organiser in the room if it's urgent.
          </p>
        </Alert>
      ) : (
        <form className="grid gap-3" onSubmit={(e) => void submit(e)} noValidate>
          <FormField
            label="What's wrong? (optional)"
            description="Say what you were trying to do and what happened. Never paste a password or key."
            error={tooLong ? `Keep it under ${String(MESSAGE_MAX)} characters.` : undefined}
          >
            <Textarea
              value={message}
              rows={4}
              onChange={(e) => {
                setMessage(e.target.value)
              }}
            />
          </FormField>
          {problem && (
            <p role="alert" className="text-sm font-medium text-destructive-subtle-foreground">
              {problem}
            </p>
          )}
          <div>
            <Button
              type="submit"
              busy={sending}
              disabled={tooLong}
              className="w-full max-sm:h-11 sm:w-auto"
            >
              <SendIcon aria-hidden="true" />
              {sending ? 'Sending…' : 'Send to the organisers'}
            </Button>
          </div>
        </form>
      )}

      <div className="grid gap-2">
        <p className="text-sm text-muted-foreground">
          Working in the terminal? This sends your computer's check results with your request:
        </p>
        <CodeBlock
          code="creator doctor --send"
          label="Send your computer's check results"
          title="Terminal"
          copyLabel="Copy the command"
          copiedMessage="Command copied. Paste it into your terminal."
          prompt
        />
      </div>

      <div className="grid gap-3">
        <h3 className="type-h4">Your team's requests</h3>
        {requests.isPending && (
          <div aria-busy="true" className="grid gap-2">
            <span className="sr-only" role="status">
              Loading your team's help requests…
            </span>
            <SkeletonText lines={2} />
          </div>
        )}
        {requests.isError && (
          <p role="alert" className="text-sm font-medium text-destructive-subtle-foreground">
            We couldn't load your team's help requests. {errorMessage(requests.error)}
          </p>
        )}
        {requests.data && list.length === 0 && (
          <p className="flex items-center gap-2 text-sm text-muted-foreground">
            <InboxIcon aria-hidden="true" className="size-4" />
            No requests yet. What your team sends shows here, with who is looking at it.
          </p>
        )}
        {list.length > 0 && (
          <ul aria-label="Your team's help requests" className="grid gap-3">
            {list.map((request) => (
              <RequestItem key={request.id} request={request} timeZone={timeZone} />
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}

function progress(request: ListedRequest, timeZone: string): TimelineItem[] {
  const who = request.handled_by?.display_name
  const items: TimelineItem[] = [
    {
      id: 'sent',
      title: request.source === 'creator' ? 'Sent from Creator' : 'Sent',
      time: { dateTime: request.created_at, label: formatWhen(request.created_at, timeZone) },
      icon: <SendIcon />,
    },
  ]
  if (request.status !== 'open') {
    items.push({
      id: 'picked-up',
      title: who ? `${who} picked it up` : 'An organiser picked it up',
      time: { dateTime: request.updated_at, label: formatWhen(request.updated_at, timeZone) },
      icon: <UserRoundIcon />,
      tone: 'info',
    })
  }
  if (request.status === 'resolved') {
    const at = request.resolved_at ?? request.updated_at
    items.push({
      id: 'resolved',
      title: 'Resolved',
      time: { dateTime: at, label: formatWhen(at, timeZone) },
      icon: <CheckIcon />,
      tone: 'success',
    })
  }
  return items
}

function RequestItem({ request, timeZone }: { request: ListedRequest; timeZone: string }) {
  const status = STATUS[request.status]
  const asker = request.mine ? 'You' : (request.raised_by?.display_name ?? 'A teammate')
  return (
    <li className="grid gap-3 rounded-lg border bg-card p-4 text-sm">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <LiveStatus status={STATUS_DOT[request.status]}>{status.label}</LiveStatus>
        <span className="text-muted-foreground">
          {asker} asked {formatWhen(request.created_at, timeZone)}
          {request.source === 'creator'
            ? ` from Creator, with ${request.mine ? 'your' : 'their'} check results`
            : ''}
        </span>
      </div>
      <p aria-live="polite" className="font-medium">
        {statusSentence(request)}
      </p>
      {request.message && (
        <p className="break-words whitespace-pre-line text-muted-foreground">
          <span className="font-medium text-foreground">You wrote: </span>
          {request.message}
        </p>
      )}
      {request.redactions > 0 && (
        <p className="text-muted-foreground">
          Something that looked like a password or key was removed before it was kept.
        </p>
      )}
      {request.note && (
        <div className="rounded-md border bg-subtle p-3">
          <p className="font-medium">
            A note from {request.handled_by?.display_name ?? 'the organisers'}:
          </p>
          <p className="break-words whitespace-pre-line">{request.note}</p>
        </div>
      )}
      <Timeline items={progress(request, timeZone)} label="What happened to this request" />
    </li>
  )
}
