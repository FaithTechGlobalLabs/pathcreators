import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useId, useRef, useState, type SyntheticEvent } from 'react'
import { Navigate } from 'react-router'

import { signInPath } from '../../app/auth/paths'
import { useSession } from '../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { Card, CardContent } from '../../components/ui/card'
import { Checkbox } from '../../components/ui/checkbox'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { Label } from '../../components/ui/label'
import {
  approveRequest,
  denyRequest,
  deviceErrorMessage,
  lookupRequest,
  normaliseCode,
  rememberCode,
  takeRememberedCode,
  type Blocked,
  type Decision,
  type DeviceRequest,
} from './api'

/** Read `#code=…` once and take it out of the address bar and the history. */
function takeCodeFromUrl(): string | null {
  const params = new URLSearchParams(window.location.hash.replace(/^#/, ''))
  const code = params.get('code')
  if (window.location.hash) {
    window.history.replaceState(
      window.history.state,
      '',
      window.location.pathname + window.location.search,
    )
  }
  return code ? normaliseCode(code) : null
}

function initialCode(): string | null {
  return takeCodeFromUrl() ?? takeRememberedCode()
}

/**
 * /device: approve a `creator login` (RFC 8628 verification page, E06.S1, INS-02).
 *
 * It needs the web session. A signed-out person is sent to sign in and comes back here; the
 * code from the link waits in this tab meanwhile (it is never put in a URL the server sees).
 *
 * Against phishing (someone sending you a link with *their* code), the page shows the code to
 * compare with your terminal, which program and computer asked, and whether the request came
 * from the network you are on; Approve stays off until you tick "I started this myself".
 */
export function DevicePage() {
  const session = useSession()
  const [code] = useState(initialCode)

  if (session.isPending) {
    return (
      <p role="status" className="text-muted-foreground">
        Checking that you're signed in…
      </p>
    )
  }
  if (session.isError) {
    return (
      <Alert variant="destructive" role="alert">
        <AlertTitle>We couldn't check that you're signed in.</AlertTitle>
        <AlertDescription>
          <p>PathCreators didn't answer. Check your internet connection, then try again.</p>
        </AlertDescription>
      </Alert>
    )
  }
  if (!session.data.authenticated) {
    if (code) rememberCode(code)
    return <Navigate to={signInPath('/device')} replace />
  }
  return <Approval initial={code} />
}

function Approval({ initial }: { initial: string | null }) {
  const client = useQueryClient()
  const [typed, setTyped] = useState(initial ?? '')
  const [typedError, setTypedError] = useState<string | null>(null)
  const [request, setRequest] = useState<{ code: string; data: DeviceRequest } | null>(null)
  const [decision, setDecision] = useState<Decision | null>(null)

  const lookup = useMutation({
    mutationFn: (value: string) => lookupRequest(client, value),
    onSuccess: (data, value) => {
      setRequest({ code: value, data })
    },
  })
  const started = useRef(false)
  useEffect(() => {
    // A code from the link is looked up straight away; nothing is approved without a click.
    if (initial && !started.current) {
      started.current = true
      lookup.mutate(initial)
    }
  }, [initial, lookup])

  function submit(event: SyntheticEvent) {
    event.preventDefault()
    const value = normaliseCode(typed)
    if (!value) {
      setTypedError('Type the 8 letters your terminal shows, like WDJB-MJHT.')
      return
    }
    setTypedError(null)
    lookup.mutate(value)
  }

  if (decision) return <Done decision={decision} />
  if (request) {
    return (
      <Review
        code={request.code}
        request={request.data}
        onDecided={setDecision}
        onBack={() => {
          setRequest(null)
          lookup.reset()
        }}
      />
    )
  }
  return (
    <section className="mx-auto max-w-lg space-y-6">
      <h1 className="text-2xl">Connect Creator to your team</h1>
      <p>
        You ran <code className="font-mono">creator login</code> in a terminal. Type the code it
        shows to connect that computer to your PathCreators team.
      </p>
      {lookup.isError && (
        <Alert variant="destructive" role="alert">
          <AlertTitle>{deviceErrorMessage(lookup.error)}</AlertTitle>
        </Alert>
      )}
      <form onSubmit={submit} className="space-y-4" noValidate>
        <FormField
          label="Code from your terminal"
          description="8 letters, like WDJB-MJHT. Capitals and the dash don't matter."
          error={typedError ?? undefined}
        >
          <Input
            value={typed}
            onChange={(e) => {
              setTyped(e.target.value)
            }}
            autoComplete="off"
            autoCapitalize="characters"
            spellCheck={false}
            className="max-w-48 font-mono text-lg tracking-widest"
          />
        </FormField>
        <Button type="submit" disabled={lookup.isPending}>
          {lookup.isPending ? 'Checking…' : 'Continue'}
        </Button>
      </form>
    </section>
  )
}

function minutesAgo(iso: string): string {
  const minutes = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000))
  if (minutes === 0) return 'just now'
  return minutes === 1 ? '1 minute ago' : `${String(minutes)} minutes ago`
}

function formatWindow(opens: string, closes: string): string {
  const fmt = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })
  return `${fmt.format(new Date(opens))} to ${fmt.format(new Date(closes))}`
}

function blockedText(b: Blocked): string {
  switch (b.reason) {
    case 'team_pending':
      return `${b.team_name} (${b.event_name}) isn't approved yet. Builders can connect once an event manager approves the team.`
    case 'team_rejected':
      return `${b.team_name} (${b.event_name}) wasn't approved by the event manager.`
    case 'not_builder':
      return `You're not marked as a builder on ${b.team_name} (${b.event_name}). Builders are the people who use Claude Code; your team page shows who they are.`
    case 'event_over':
      return `${b.event_name} is over, so its AI access has ended.`
    case 'suspended':
      return `An event manager has paused AI access for you on ${b.team_name} (${b.event_name}), so you can't connect a computer right now. Ask them if you think this is a mistake.`
  }
}

function Review({
  code,
  request,
  onDecided,
  onBack,
}: {
  code: string
  request: DeviceRequest
  onDecided: (d: Decision) => void
  onBack: () => void
}) {
  const client = useQueryClient()
  const groupId = useId()
  const only = request.teams.length === 1 ? request.teams[0] : undefined
  const [teamId, setTeamId] = useState(only?.team_id ?? '')
  const [confirmed, setConfirmed] = useState(false)
  const approve = useMutation({
    mutationFn: () => approveRequest(client, code, teamId),
    onSuccess: onDecided,
  })
  const deny = useMutation({ mutationFn: () => denyRequest(client, code), onSuccess: onDecided })
  const error = approve.error ?? deny.error
  const busy = approve.isPending || deny.isPending
  const canApprove = request.teams.length > 0

  return (
    <section className="mx-auto max-w-lg space-y-6">
      <h1 className="text-2xl">Connect this computer to your team?</h1>
      <Card>
        <CardContent className="space-y-3 pt-6">
          <p className="text-muted-foreground">Check that your terminal shows exactly this code:</p>
          <p className="font-mono text-3xl font-semibold tracking-widest">{code}</p>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
            <dt className="text-muted-foreground">Program</dt>
            <dd>{request.client_name}</dd>
            {request.device_name && (
              <>
                <dt className="text-muted-foreground">Computer name</dt>
                <dd>
                  {request.device_name}{' '}
                  <span className="text-muted-foreground">(reported by the computer)</span>
                </dd>
              </>
            )}
            <dt className="text-muted-foreground">Asked</dt>
            <dd>{minutesAgo(request.requested_at)}</dd>
          </dl>
          {request.same_network === true && (
            <p className="text-muted-foreground">It was started from the network you're on now.</p>
          )}
        </CardContent>
      </Card>
      {request.same_network === false && (
        <Alert variant="warning">
          <AlertTitle>
            This sign-in was started on a different network from this browser.
          </AlertTitle>
          <AlertDescription>
            <p>
              That's normal if your computer uses another connection (a phone hotspot, a VPN). If
              you didn't just run <code className="font-mono">creator login</code> yourself, deny
              it: someone may be trying to use your account.
            </p>
          </AlertDescription>
        </Alert>
      )}
      {error && (
        <Alert variant="destructive" role="alert">
          <AlertTitle>{deviceErrorMessage(error)}</AlertTitle>
        </Alert>
      )}

      {canApprove ? (
        <div className="space-y-4">
          {only ? (
            <p>
              It will use AI for <strong>{only.team_name}</strong> at {only.event_name} (AI window{' '}
              {formatWindow(only.window_opens_at, only.window_closes_at)}).
            </p>
          ) : (
            <fieldset className="space-y-2">
              <legend className="mb-2">Which team is this computer for?</legend>
              {request.teams.map((t) => (
                <div key={t.team_id} className="flex items-center gap-2">
                  <input
                    type="radio"
                    id={`${groupId}-${t.team_id}`}
                    name={groupId}
                    value={t.team_id}
                    checked={teamId === t.team_id}
                    onChange={() => {
                      setTeamId(t.team_id)
                    }}
                    className="size-4 accent-primary"
                  />
                  <Label htmlFor={`${groupId}-${t.team_id}`}>
                    {t.team_name} ({t.event_name})
                  </Label>
                </div>
              ))}
            </fieldset>
          )}
          <FormField label="I started this sign-in myself, on my own computer" layout="inline">
            <Checkbox
              checked={confirmed}
              onCheckedChange={(v) => {
                setConfirmed(v === true)
              }}
            />
          </FormField>
          <div className="flex flex-wrap gap-3">
            <Button
              onClick={() => {
                approve.mutate()
              }}
              disabled={!confirmed || teamId === '' || busy}
            >
              {approve.isPending ? 'Approving…' : 'Approve'}
            </Button>
            <Button
              variant="outline"
              onClick={() => {
                deny.mutate()
              }}
              disabled={busy}
            >
              Deny
            </Button>
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          <Alert variant="destructive">
            <AlertTitle>Only builders on an approved team can connect Claude Code.</AlertTitle>
            <AlertDescription>
              {request.blocked.length === 0 ? (
                <p>
                  You're not on a team yet. Join or register a team, and mark yourself as a builder.
                </p>
              ) : (
                <ul className="list-disc space-y-1 pl-5">
                  {request.blocked.map((b) => (
                    <li key={b.team_id}>{blockedText(b)}</li>
                  ))}
                </ul>
              )}
            </AlertDescription>
          </Alert>
          <div className="flex flex-wrap gap-3">
            <Button
              variant="outline"
              onClick={() => {
                deny.mutate()
              }}
              disabled={busy}
            >
              Deny this sign-in
            </Button>
            <Button variant="ghost" onClick={onBack}>
              Use another code
            </Button>
          </div>
        </div>
      )}
    </section>
  )
}

function Done({ decision }: { decision: Decision }) {
  if (decision.status === 'approved') {
    return (
      <section className="mx-auto max-w-lg space-y-4">
        <h1 className="text-2xl">You're connected</h1>
        <p>
          Go back to your terminal: Creator is signing in to <strong>{decision.team_name}</strong> (
          {decision.event_name}). Run <code className="font-mono">creator whoami</code> to check.
        </p>
        <p className="text-muted-foreground">You can close this page.</p>
      </section>
    )
  }
  return (
    <section className="mx-auto max-w-lg space-y-4">
      <h1 className="text-2xl">Sign-in denied</h1>
      <p>Nothing was connected. If you meant to sign in, run creator login again.</p>
    </section>
  )
}
