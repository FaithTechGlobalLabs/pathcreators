import { useQueryClient } from '@tanstack/react-query'
import { ClockIcon, PowerOffIcon } from 'lucide-react'
import { useState, type SyntheticEvent } from 'react'

import { ApiError } from '../../app/auth/session'
import { Button } from '../../components/ui/button'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '../../components/ui/dialog'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { Textarea } from '../../components/ui/textarea'
import { toast } from '../../components/ui/toast'
import {
  closeWindow,
  errorMessage,
  EVENTS_QUERY_KEY,
  eventQueryKey,
  extendWindow,
  type EventItem,
} from './api'
import { formatDateTime } from './format'
import { isoToWallTime, wallTimeToInstant, wallTimeToIso } from './timezone'

/** The API's limit (backend `domain/events/window.py`). */
export const WINDOW_REASON_MAX = 500
const HOUR = 60 * 60 * 1000

/**
 * AI access controls on the event screen (EVT-03): close it now, or keep it open longer (also
 * reopens it after an early close). Builders' Creator follows within seconds; nothing needs
 * doing on their laptops. Only shown once AI access has opened.
 */
export function WindowControls({ event }: { event: EventItem }) {
  const client = useQueryClient()
  if (event.status === 'upcoming') return null

  const saved = (updated: EventItem, words: string) => {
    client.setQueryData(eventQueryKey(updated.id), updated)
    void client.invalidateQueries({ queryKey: EVENTS_QUERY_KEY, exact: true })
    toast.success(words)
  }
  const tz = event.timezone
  const closes = formatDateTime(event.window_closes_at, tz)

  return (
    <section
      aria-labelledby="ai-access-heading"
      className="grid gap-3 rounded-lg border bg-card p-card-dense"
    >
      <h2 id="ai-access-heading" className="type-h3">
        AI access
      </h2>
      <p data-testid="window-state">
        {event.status === 'open'
          ? `Builders can use Claude until ${closes}.`
          : event.window_closed_early_at
            ? `You closed AI access early, ${formatDateTime(event.window_closed_early_at, tz)}. Builders can't use Claude.`
            : `AI access closed ${closes}. Builders can't use Claude.`}
      </p>
      <p className="text-sm text-muted-foreground">
        Changes reach every builder within a minute. Nobody needs to do anything on their laptop.
      </p>
      <div className="flex flex-wrap gap-2">
        {event.status === 'open' && (
          <CloseNowDialog
            event={event}
            onSaved={(e) => {
              saved(e, 'AI access is closed. Builders see "event closed" on their next prompt.')
            }}
          />
        )}
        <ExtendDialog
          event={event}
          onSaved={(e) => {
            saved(e, `AI access now stays open until ${formatDateTime(e.window_closes_at, tz)}.`)
          }}
        />
      </div>
    </section>
  )
}

function ReasonField({
  value,
  onChange,
  error,
}: {
  value: string
  onChange: (value: string) => void
  error?: string
}) {
  return (
    <FormField
      label="Reason"
      description="Optional. It goes in the event's audit log."
      error={error}
    >
      <Textarea
        value={value}
        rows={3}
        maxLength={WINDOW_REASON_MAX * 2}
        onChange={(e) => {
          onChange(e.target.value)
        }}
      />
    </FormField>
  )
}

function CloseNowDialog({
  event,
  onSaved,
}: {
  event: EventItem
  onSaved: (event: EventItem) => void
}) {
  const client = useQueryClient()
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState('')
  const [pending, setPending] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [reasonError, setReasonError] = useState<string | undefined>()

  const submit = async (e: SyntheticEvent) => {
    e.preventDefault()
    if (reason.trim().length > WINDOW_REASON_MAX) {
      setReasonError(`Keep the reason to ${String(WINDOW_REASON_MAX)} characters or fewer.`)
      return
    }
    setPending(true)
    setProblem(null)
    try {
      const updated = await closeWindow(client, event.id, reason)
      setOpen(false)
      setReason('')
      onSaved(updated)
    } catch (error) {
      setProblem(errorMessage(error))
    } finally {
      setPending(false)
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        if (!next) {
          setProblem(null)
          setReasonError(undefined)
        }
      }}
    >
      <DialogTrigger asChild>
        <Button variant="destructive">
          <PowerOffIcon aria-hidden="true" />
          Close AI access now
        </Button>
      </DialogTrigger>
      <DialogContent>
        <form
          noValidate
          className="grid gap-4"
          onSubmit={(e) => {
            void submit(e)
          }}
        >
          <DialogHeader>
            <DialogTitle>Close AI access for {event.name} now?</DialogTitle>
            <DialogDescription>
              Every builder's next prompt in Creator says the event is closed. Their code stays safe
              in their team repos. You can reopen it by keeping AI access open longer.
            </DialogDescription>
          </DialogHeader>
          <ReasonField
            value={reason}
            onChange={(value) => {
              setReason(value)
              if (reasonError && value.trim().length <= WINDOW_REASON_MAX) setReasonError(undefined)
            }}
            error={reasonError}
          />
          {problem && (
            <p role="alert" className="text-sm font-medium text-destructive">
              {problem}
            </p>
          )}
          <DialogFooter>
            <DialogClose asChild>
              <Button type="button" variant="outline">
                Cancel
              </Button>
            </DialogClose>
            <Button type="submit" variant="destructive" busy={pending}>
              {pending ? 'Closing…' : 'Close AI access'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** A sensible first suggestion: an hour after it closes now (or from now, once closed). */
function suggestedClose(event: EventItem): string {
  const base = Math.max(Date.parse(event.window_closes_at), Date.now())
  const latest = Date.parse(event.window_latest_close)
  const target = Number.isNaN(latest) ? base + HOUR : Math.min(base + HOUR, latest)
  return isoToWallTime(new Date(target).toISOString(), event.timezone)
}

function ExtendDialog({ event, onSaved }: { event: EventItem; onSaved: (e: EventItem) => void }) {
  const client = useQueryClient()
  const tz = event.timezone
  const [open, setOpen] = useState(false)
  const [when, setWhen] = useState('')
  const [reason, setReason] = useState('')
  const [pending, setPending] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [fields, setFields] = useState<{ closes_at?: string; reason?: string }>({})
  const reopening = event.status === 'ended'
  const latest = formatDateTime(event.window_latest_close, tz)

  const submit = async (e: SyntheticEvent) => {
    e.preventDefault()
    const instant = wallTimeToInstant(when, tz)
    const next: typeof fields = {}
    if (Number.isNaN(instant)) next.closes_at = 'Enter the date and time AI access should close.'
    else if (instant <= Math.max(Date.now(), Date.parse(event.window_closes_at)))
      next.closes_at = reopening
        ? 'Pick a time in the future.'
        : 'Pick a time later than when AI access closes now.'
    if (reason.trim().length > WINDOW_REASON_MAX)
      next.reason = `Keep the reason to ${String(WINDOW_REASON_MAX)} characters or fewer.`
    setFields(next)
    if (Object.keys(next).length > 0) return
    setPending(true)
    setProblem(null)
    try {
      const updated = await extendWindow(client, event.id, wallTimeToIso(when, tz), reason)
      setOpen(false)
      setReason('')
      onSaved(updated)
    } catch (error) {
      if (error instanceof ApiError && Object.keys(error.fields).length > 0) {
        setFields(error.fields)
      } else {
        setProblem(errorMessage(error))
      }
    } finally {
      setPending(false)
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        if (next) setWhen(suggestedClose(event))
        else {
          setProblem(null)
          setFields({})
        }
      }}
    >
      <DialogTrigger asChild>
        <Button variant={reopening ? 'default' : 'outline'}>
          <ClockIcon aria-hidden="true" />
          {reopening ? 'Reopen AI access' : 'Keep AI access open longer'}
        </Button>
      </DialogTrigger>
      <DialogContent>
        <form
          noValidate
          className="grid gap-4"
          onSubmit={(e) => {
            void submit(e)
          }}
        >
          <DialogHeader>
            <DialogTitle>
              {reopening ? `Reopen AI access for ${event.name}` : `Keep AI access open longer`}
            </DialogTitle>
            <DialogDescription>
              Builders keep working with the sign-in they have. AI access can stay open until{' '}
              {latest} at the latest, even after the event ends.
            </DialogDescription>
          </DialogHeader>
          <FormField
            label="Close AI access at"
            description={`In the event's time zone (${tz}).`}
            error={fields.closes_at}
            required
          >
            <Input
              type="datetime-local"
              value={when}
              max={isoToWallTime(event.window_latest_close, tz)}
              onChange={(e) => {
                setWhen(e.target.value)
                // Checked again on the next try: the old error goes once the time changes (#34).
                if (fields.closes_at) setFields((current) => ({ ...current, closes_at: undefined }))
              }}
            />
          </FormField>
          <ReasonField
            value={reason}
            onChange={(value) => {
              setReason(value)
              if (fields.reason && value.trim().length <= WINDOW_REASON_MAX)
                setFields((current) => ({ ...current, reason: undefined }))
            }}
            error={fields.reason}
          />
          {problem && (
            <p role="alert" className="text-sm font-medium text-destructive">
              {problem}
            </p>
          )}
          <DialogFooter>
            <DialogClose asChild>
              <Button type="button" variant="outline">
                Cancel
              </Button>
            </DialogClose>
            <Button type="submit" busy={pending}>
              {pending ? 'Saving…' : reopening ? 'Reopen AI access' : 'Save new closing time'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
