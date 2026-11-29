import { useQuery, useQueryClient } from '@tanstack/react-query'
import { BellRingIcon } from 'lucide-react'
import { useState, type ReactNode } from 'react'

import type { Schemas } from '../../../api/client'
import { ApiError, fieldMessages, sendJson } from '../../../app/auth/session'
import { Alert, AlertDescription } from '../../../components/ui/alert'
import { Badge } from '../../../components/ui/badge'
import { Button } from '../../../components/ui/button'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '../../../components/ui/dialog'
import { EmptyState } from '../../../components/ui/empty-state'
import { FormField } from '../../../components/ui/form-field'
import { Input } from '../../../components/ui/input'
import { useConsoleEvent } from '../layout/console-event'
import type { ConsolePanel } from '../registry'

/**
 * Console panel: alerts for the chosen event (E12.S3, OPS-04, NFR-04). The event's managers
 * see what went wrong (setup failures, teams at 80 % / 100 % of their quota, AI capacity,
 * gateway errors), builder sign-ins that look misused (one token from many networks, bursts)
 * with "pause AI" (E06.S4) and "sign out this computer", and the chat webhook alerts are posted
 * to. The webhook address is write-only: it goes in and is never shown again.
 * Backend: `backend/src/pathcreators/alerts/router.py`.
 */

type EventAlerts = Schemas['EventAlertsOut']
type AlertItem = Schemas['AlertOut']
type TokenFlag = Schemas['TokenFlagOut']
type WebhookStatus = Schemas['WebhookOut']

const POLL_MS = 30_000
const quiet = { updateSession: false } as const

function alertsUrl(eventId: string) {
  return `/api/alerts/events/${encodeURIComponent(eventId)}`
}

function queryKey(eventId: string) {
  return ['alerts', 'event', eventId] as const
}

const CATCH_ALL = "This didn't work, and it's on our side. Try again in a minute."

function messageFor(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 403) {
      return "Your account can't manage this event. Ask a FaithTech admin if you think it should."
    }
    if (error.code === 'not_signed_in')
      return 'Your session has ended. Sign in again, then try once more.'
    if (error.code === 'csrf_failed') return 'This page is out of date. Reload it, then try again.'
    if (error.code.startsWith('http_')) return CATCH_ALL
    return error.message
  }
  return "We couldn't reach PathCreators. Check your internet connection, then try again."
}

async function fetchAlerts(eventId: string): Promise<EventAlerts> {
  const response = await fetch(alertsUrl(eventId), {
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) {
    let code = `http_${String(response.status)}`
    let message = CATCH_ALL
    let fields: Record<string, string> = {}
    try {
      const body = (await response.json()) as {
        detail?: { code?: string; message?: string; fields?: unknown }
      }
      code = body.detail?.code ?? code
      message = body.detail?.message ?? message
      fields = fieldMessages(body.detail?.fields)
    } catch {
      // Not JSON: keep the status.
    }
    throw new ApiError(response.status, code, message, fields)
  }
  return (await response.json()) as EventAlerts
}

function formatWhen(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat('en-GB', {
    timeZone,
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  }).format(new Date(iso))
}

const NOT_SENT: Record<string, string> = {
  cooldown:
    'Not emailed yet: the same alert went out less than 30 minutes ago. It goes out then if it’s still happening.',
  event_limit:
    'Not emailed yet: this event had many alerts in the last hour. It goes out once that eases, if it’s still happening.',
  superseded: 'Not emailed: the more urgent alert about the same thing went out instead.',
}

export function AlertsPanel() {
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
        You don't manage any events, so there are no alerts to show.
      </p>
    )
  }
  return <EventAlertsView key={event.id} eventId={event.id} timeZone={event.timezone} />
}

function EventAlertsView({ eventId, timeZone }: { eventId: string; timeZone: string }) {
  const query = useQuery({
    queryKey: queryKey(eventId),
    queryFn: () => fetchAlerts(eventId),
    refetchInterval: POLL_MS,
    retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 1,
  })
  if (query.isPending) {
    return (
      <p role="status" className="text-sm text-muted-foreground">
        Loading alerts…
      </p>
    )
  }
  if (query.isError) {
    return (
      <div className="space-y-2">
        <p role="alert" className="text-sm">
          We couldn't load the alerts. {messageFor(query.error)}
        </p>
        <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
          Try again
        </Button>
      </div>
    )
  }
  const data = query.data
  return (
    <div className="space-y-6">
      {data.token_flags.length > 0 && (
        <div className="space-y-3">
          <h3 className="font-semibold">Sign-ins that look misused</h3>
          <ul aria-label="Sign-ins that look misused" className="space-y-3">
            {data.token_flags.map((flag) => (
              <FlagItem key={flag.alert_id} flag={flag} eventId={eventId} timeZone={timeZone} />
            ))}
          </ul>
        </div>
      )}
      <div className="space-y-3">
        <h3 className="font-semibold">What happened</h3>
        {data.alerts.length === 0 ? (
          <EmptyState
            icon={<BellRingIcon />}
            headingLevel={4}
            title="Nothing needs you right now"
            description="When a team's setup fails, a team reaches 80% or 100% of its AI budget, AI capacity runs low or requests start failing, it shows up here and the event's managers get an email."
          />
        ) : (
          <ul aria-label="Alerts" className="space-y-3">
            {data.alerts.map((alert) => (
              <AlertRow key={alert.id} alert={alert} timeZone={timeZone} />
            ))}
          </ul>
        )}
      </div>
      <WebhookSettings eventId={eventId} status={data.webhook} />
    </div>
  )
}

function AlertRow({ alert, timeZone }: { alert: AlertItem; timeZone: string }) {
  return (
    <li className="space-y-1 rounded-md border p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="font-medium break-words">{alert.headline}</h4>
        <div className="flex flex-wrap gap-1">
          {alert.platform && <Badge variant="info">All events</Badge>}
          <Badge variant={alert.active ? 'destructive' : 'secondary'}>
            {alert.active ? 'Still happening' : 'Cleared'}
          </Badge>
        </div>
      </div>
      <p className="text-sm">{alert.detail}</p>
      <p className="text-sm text-muted-foreground">{alert.next_step}</p>
      <p className="text-xs text-muted-foreground">
        Since {formatWhen(alert.fired_at, timeZone)}
        {alert.cleared_at &&
          !alert.active &&
          ` · cleared ${formatWhen(alert.cleared_at, timeZone)}`}
      </p>
      {!alert.sent && alert.suppressed_reason && (
        <p className="text-xs text-muted-foreground">{NOT_SENT[alert.suppressed_reason]}</p>
      )}
    </li>
  )
}

function FlagItem({
  flag,
  eventId,
  timeZone,
}: {
  flag: TokenFlag
  eventId: string
  timeZone: string
}) {
  const client = useQueryClient()
  const builder = flag.builder_name ?? 'A builder'
  const what =
    flag.kind === 'token_many_networks'
      ? `Used from ${String(flag.networks ?? 0)} networks`
      : `${String(flag.requests ?? 0)} requests in a short burst`
  const refresh = () => client.invalidateQueries({ queryKey: queryKey(eventId) })
  const pause = async () => {
    if (!flag.team_id || !flag.builder_user_id) return
    await sendJson(
      client,
      'POST',
      `/api/events/${encodeURIComponent(eventId)}/teams/${encodeURIComponent(flag.team_id)}/members/${encodeURIComponent(flag.builder_user_id)}/suspend`,
      { reason: 'Their sign-in looked misused (alert).' },
      quiet,
    )
    await refresh()
  }
  const signOut = async () => {
    await sendJson(
      client,
      'POST',
      `${alertsUrl(eventId)}/tokens/${encodeURIComponent(flag.token_id)}/revoke`,
      undefined,
      quiet,
    )
    await refresh()
  }
  return (
    <li className="space-y-2 rounded-md border p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="font-medium break-words">
          {builder}
          {flag.team_name && <span className="text-muted-foreground"> · {flag.team_name}</span>}
        </h4>
        <div className="flex flex-wrap gap-1">
          <Badge variant={flag.active ? 'destructive' : 'secondary'}>
            {flag.active ? 'Still happening' : 'Stopped'}
          </Badge>
          {flag.builder_paused && <Badge variant="warning">AI paused</Badge>}
          {flag.signed_out && <Badge variant="outline">Signed out</Badge>}
        </div>
      </div>
      <p className="text-sm">
        {what}
        {flag.device_name && ` · computer: ${flag.device_name}`} · since{' '}
        {formatWhen(flag.fired_at, timeZone)}
      </p>
      <p className="text-sm text-muted-foreground">
        Check with the builder first: switching networks (home, phone hotspot) is normal, three or
        more in a few minutes usually isn't.
      </p>
      <div className="flex flex-wrap gap-2">
        {!flag.builder_paused && flag.builder_user_id && flag.team_id && (
          <Confirm
            label="Pause AI"
            accessibleLabel={`Pause AI for ${builder}`}
            title={`Pause AI for ${builder}?`}
            description="Their AI access stops at once, on every computer, until you restore it from the event's access list."
            confirmLabel="Pause AI"
            pendingLabel="Pausing…"
            onConfirm={pause}
          />
        )}
        {!flag.signed_out && (
          <Confirm
            label="Sign out this computer"
            accessibleLabel={`Sign out ${builder}'s computer`}
            title="Sign out this computer?"
            description="This sign-in stops working within a few seconds. The builder can sign in again with creator login; if the token was shared, the copy stops working too."
            confirmLabel="Sign out"
            pendingLabel="Signing out…"
            onConfirm={signOut}
          />
        )}
      </div>
    </li>
  )
}

function Confirm({
  label,
  accessibleLabel,
  title,
  description,
  confirmLabel,
  pendingLabel,
  onConfirm,
}: {
  label: string
  accessibleLabel: string
  title: string
  description: ReactNode
  confirmLabel: string
  pendingLabel: string
  onConfirm: () => Promise<unknown>
}) {
  const [open, setOpen] = useState(false)
  const [pending, setPending] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const confirm = async () => {
    setPending(true)
    setProblem(null)
    try {
      await onConfirm()
      setOpen(false)
    } catch (error) {
      setProblem(messageFor(error))
    } finally {
      setPending(false)
    }
  }
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        if (!next) setProblem(null)
      }}
    >
      <DialogTrigger asChild>
        <Button variant="outline" size="sm" aria-label={accessibleLabel}>
          {label}
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        {problem && (
          <p role="alert" className="text-sm font-medium text-destructive">
            {problem}
          </p>
        )}
        <DialogFooter>
          <DialogClose asChild>
            <Button variant="outline">Cancel</Button>
          </DialogClose>
          <Button disabled={pending} onClick={() => void confirm()}>
            {pending ? pendingLabel : confirmLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function WebhookSettings({ eventId, status }: { eventId: string; status: WebhookStatus }) {
  const client = useQueryClient()
  const [value, setValue] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const url = `${alertsUrl(eventId)}/webhook`

  const run = async (action: () => Promise<string>) => {
    setBusy(true)
    setError(null)
    setNote(null)
    try {
      setNote(await action())
      await client.invalidateQueries({ queryKey: queryKey(eventId) })
    } catch (caught) {
      setError(messageFor(caught))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-3 border-t pt-4">
      <h3 className="font-semibold">Chat alerts</h3>
      <p className="text-sm text-muted-foreground">
        {status.configured
          ? 'Alerts are also posted to your chat channel. The webhook address is stored encrypted and can’t be shown again.'
          : 'Alerts go to the event’s managers by email. To post them to a chat channel too, paste a Slack-compatible incoming webhook address.'}
      </p>
      {note && (
        <Alert>
          <AlertDescription>{note}</AlertDescription>
        </Alert>
      )}
      <form
        className="space-y-2"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          void run(async () => {
            try {
              await sendJson<WebhookStatus>(client, 'PUT', url, { url: value }, quiet)
            } finally {
              setValue('')
            }
            return 'Saved. Send a test message to check it reaches your channel.'
          })
        }}
      >
        <FormField
          label={status.configured ? 'Replace the webhook address' : 'Webhook address'}
          description="Starts with https://, for example from Slack's Incoming Webhooks app."
          error={error ?? undefined}
        >
          <Input
            type="password"
            autoComplete="off"
            spellCheck={false}
            value={value}
            onChange={(e) => {
              setValue(e.target.value)
            }}
          />
        </FormField>
        <div className="flex flex-wrap gap-2">
          <Button type="submit" size="sm" disabled={busy || value.trim() === ''}>
            {busy ? 'Saving…' : 'Save webhook'}
          </Button>
          {status.configured && (
            <>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() => {
                  void run(async () => {
                    await sendJson(client, 'POST', `${url}/test`, undefined, quiet)
                    return 'Test message sent. Check your chat channel.'
                  })
                }}
              >
                Send a test message
              </Button>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                disabled={busy}
                onClick={() => {
                  void run(async () => {
                    await sendJson(client, 'DELETE', url, undefined, quiet)
                    return 'Removed. Alerts now go by email only.'
                  })
                }}
              >
                Remove webhook
              </Button>
            </>
          )}
        </div>
      </form>
    </div>
  )
}

export const panel: ConsolePanel = {
  id: 'alerts',
  title: 'Alerts',
  order: 5,
  wide: true,
  Component: AlertsPanel,
}
