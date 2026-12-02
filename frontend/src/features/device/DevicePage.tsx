import { useMutation, useQueryClient } from '@tanstack/react-query'
import { CircleCheckIcon, CircleXIcon, ShieldCheckIcon, TerminalIcon } from 'lucide-react'
import { useEffect, useId, useRef, useState, type ReactNode, type SyntheticEvent } from 'react'
import { Link, Navigate } from 'react-router'

import { signInPath } from '../../app/auth/paths'
import { useSession } from '../../app/auth/session'
import { cn } from '../../components/cn'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { Card } from '../../components/ui/card'
import { Checkbox } from '../../components/ui/checkbox'
import { CopyField } from '../../components/ui/copy-button'
import { ErrorState } from '../../components/ui/error-state'
import { FocusedLayout } from '../../components/ui/focused-layout'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { Skeleton } from '../../components/ui/skeleton'
import { focusRing } from '../../components/ui/styles'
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

/**
 * Read `#code=…` once and take it out of the address bar and the history. The page can mount
 * again before it uses the code (the shell swaps its frame once the session loads, StrictMode),
 * so the code read is kept until `forgetTakenCode`.
 */
let taken: string | null = null
function takeCodeFromUrl(): string | null {
  const params = new URLSearchParams(window.location.hash.replace(/^#/, ''))
  const code = params.get('code')
  if (window.location.hash) {
    window.history.replaceState(
      window.history.state,
      '',
      window.location.pathname + window.location.search,
    )
    taken = code ? normaliseCode(code) : null
  }
  return taken
}

/** The code from the link has been looked up (or the page is done with it). */
function forgetTakenCode() {
  taken = null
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
      <FocusedLayout aria-busy="true">
        <p role="status" className="sr-only">
          Checking that you're signed in…
        </p>
        <Skeleton className="h-9 w-3/4" />
        <Skeleton className="h-48 w-full rounded-lg" />
      </FocusedLayout>
    )
  }
  if (session.isError) {
    return (
      <ErrorState
        title="We couldn't check that you're signed in"
        reason={
          <p role="alert">
            PathCreators didn't answer. Check your internet connection, then try again.
          </p>
        }
        primaryAction={
          <Button
            onClick={() => {
              void session.refetch()
            }}
          >
            Try again
          </Button>
        }
      />
    )
  }
  if (!session.data.authenticated) {
    if (code) rememberCode(code)
    forgetTakenCode()
    return <Navigate to={signInPath('/device')} replace />
  }
  return <Approval initial={code} />
}

interface Outcome {
  decision: Decision
  /** The team it was approved for (the answer names it, but not its id). */
  teamId: string | null
}

function Approval({ initial }: { initial: string | null }) {
  const client = useQueryClient()
  const [typed, setTyped] = useState(initial ?? '')
  const [typedError, setTypedError] = useState<string | null>(null)
  const [request, setRequest] = useState<{ code: string; data: DeviceRequest } | null>(null)
  const [outcome, setOutcome] = useState<Outcome | null>(null)
  const input = useRef<HTMLInputElement>(null)

  const lookup = useMutation({
    mutationFn: (value: string) => lookupRequest(client, value),
    onSuccess: (data, value) => {
      setRequest({ code: value, data })
    },
    onError: () => {
      input.current?.focus()
    },
  })
  const started = useRef(false)
  useEffect(() => {
    // A code from the link is looked up straight away; nothing is approved without a click.
    if (initial && !started.current) {
      started.current = true
      forgetTakenCode()
      lookup.mutate(initial)
    }
  }, [initial, lookup])

  function submit(event: SyntheticEvent) {
    event.preventDefault()
    const value = normaliseCode(typed)
    if (!value) {
      setTypedError('Type the 8 letters your terminal shows, like WDJB-MJHT.')
      input.current?.focus()
      return
    }
    setTypedError(null)
    lookup.mutate(value)
  }

  if (outcome) return <Done outcome={outcome} />
  if (request) {
    return (
      <Review
        code={request.code}
        request={request.data}
        onDecided={setOutcome}
        onBack={() => {
          setRequest(null)
          lookup.reset()
        }}
      />
    )
  }
  // The code from a link is being looked up: a placeholder shaped like the review.
  if (initial && lookup.isPending) {
    return (
      <FocusedLayout aria-busy="true">
        <p role="status" className="sr-only">
          Checking the code…
        </p>
        <Skeleton className="h-9 w-3/4" />
        <Skeleton className="h-56 w-full rounded-lg" />
      </FocusedLayout>
    )
  }
  return (
    <FocusedLayout
      title="Connect Creator to your team"
      description={
        <>
          You ran <code className="font-mono text-foreground">creator login</code> in a terminal.
          Type the code it shows to connect that computer to your PathCreators team.
        </>
      }
    >
      <Card className="p-card">
        <form onSubmit={submit} className="grid gap-4" noValidate>
          <FormField
            label="Code from your terminal"
            description="8 letters, like WDJB-MJHT. Capitals and the dash don't matter."
            error={typedError ?? (lookup.isError ? deviceErrorMessage(lookup.error) : undefined)}
          >
            <Input
              ref={input}
              value={typed}
              onChange={(e) => {
                setTyped(e.target.value)
                if (lookup.isError) lookup.reset()
              }}
              autoComplete="off"
              autoCapitalize="characters"
              spellCheck={false}
              maxLength={12}
              className="h-14 text-center font-mono text-2xl tracking-[0.3em] uppercase md:h-14 md:text-2xl"
            />
          </FormField>
          <Button type="submit" size="lg" className="w-full" busy={lookup.isPending}>
            {lookup.isPending ? 'Checking…' : 'Continue'}
          </Button>
        </form>
      </Card>
    </FocusedLayout>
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

/** The code, big, one letter per tile, to compare with the terminal. */
function CodeDisplay({ code }: { code: string }) {
  return (
    <p data-testid="device-code" className="text-center">
      {/* Read out as the code itself; the tiles are for the eyes. */}
      <span className="sr-only">{code}</span>
      <span
        aria-hidden="true"
        className="flex w-full items-center justify-center gap-1 font-mono text-xl font-semibold text-foreground sm:gap-2 sm:text-3xl"
      >
        {/* Letters as generated content, so the code is text once (the sr-only copy). */}
        {code.split('').map((char, i) => (
          <span
            key={i}
            data-char={char}
            className={
              char === '-'
                ? 'shrink-0 px-0.5 text-muted-foreground before:content-[attr(data-char)]'
                : 'inline-flex h-11 max-w-11 min-w-0 flex-1 basis-0 items-center justify-center rounded-md border border-border-strong bg-background before:content-[attr(data-char)] sm:h-14'
            }
          />
        ))}
      </span>
    </p>
  )
}

/** The request being approved: the code to compare, and who asked. */
function RequestCard({ code, request }: { code: string; request: DeviceRequest }) {
  return (
    <Card className="grid gap-5 p-4 sm:p-card">
      <div className="grid gap-3">
        <p className="text-center text-sm text-muted-foreground">
          Check that your terminal shows exactly this code:
        </p>
        <CodeDisplay code={code} />
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 border-t pt-4 text-sm">
        <dt className="text-muted-foreground">Program</dt>
        <dd className="text-foreground">{request.client_name}</dd>
        {request.device_name && (
          <>
            <dt className="text-muted-foreground">Computer name</dt>
            <dd className="text-foreground">
              {request.device_name}{' '}
              <span className="text-muted-foreground">(reported by the computer)</span>
            </dd>
          </>
        )}
        <dt className="text-muted-foreground">Asked</dt>
        <dd className="text-foreground">{minutesAgo(request.requested_at)}</dd>
      </dl>
      {request.same_network === true && (
        <p className="flex items-center gap-2 text-sm text-muted-foreground">
          <ShieldCheckIcon aria-hidden="true" className="size-4 text-success-subtle-foreground" />
          It was started from the network you're on now.
        </p>
      )}
    </Card>
  )
}

function Review({
  code,
  request,
  onDecided,
  onBack,
}: {
  code: string
  request: DeviceRequest
  onDecided: (outcome: Outcome) => void
  onBack: () => void
}) {
  const client = useQueryClient()
  const groupId = useId()
  const hintId = useId()
  const only = request.teams.length === 1 ? request.teams[0] : undefined
  const [teamId, setTeamId] = useState(only?.team_id ?? '')
  const [confirmed, setConfirmed] = useState(false)
  const approve = useMutation({
    mutationFn: () => approveRequest(client, code, teamId),
    onSuccess: (decision) => {
      onDecided({ decision, teamId })
    },
  })
  const deny = useMutation({
    mutationFn: () => denyRequest(client, code),
    onSuccess: (decision) => {
      onDecided({ decision, teamId: null })
    },
  })
  const error = approve.error ?? deny.error

  if (request.teams.length === 0) {
    return (
      <NotABuilder
        code={code}
        request={request}
        error={error}
        denying={deny.isPending}
        onDeny={() => {
          deny.mutate()
        }}
        onBack={onBack}
      />
    )
  }

  const ready = confirmed && teamId !== ''
  return (
    <FocusedLayout title="Connect this computer to your team?">
      <RequestCard code={code} request={request} />
      {request.same_network === false && (
        <Alert variant="warning" icon>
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
        <Alert variant="destructive" role="alert" icon>
          <AlertTitle>{deviceErrorMessage(error)}</AlertTitle>
        </Alert>
      )}

      <div className="grid gap-5">
        {only ? (
          <p className="text-[0.9375rem] leading-6">
            It will use AI for <strong>{only.team_name}</strong> at {only.event_name} (AI window{' '}
            {formatWindow(only.window_opens_at, only.window_closes_at)}).
          </p>
        ) : (
          <fieldset className="grid gap-2">
            <legend className="mb-2 text-[0.9375rem] font-medium">
              Which team is this computer for?
            </legend>
            {request.teams.map((t) => (
              <label
                key={t.team_id}
                htmlFor={`${groupId}-${t.team_id}`}
                className={cn(
                  'flex min-h-11 cursor-pointer items-center gap-3 rounded-lg border px-4 py-2 transition-colors hover:bg-hover',
                  teamId === t.team_id && 'border-border-strong bg-subtle',
                )}
              >
                <input
                  type="radio"
                  id={`${groupId}-${t.team_id}`}
                  name={groupId}
                  value={t.team_id}
                  checked={teamId === t.team_id}
                  onChange={() => {
                    setTeamId(t.team_id)
                  }}
                  className={cn('size-4 accent-primary', focusRing)}
                />
                <span>
                  {t.team_name} ({t.event_name})
                </span>
              </label>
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
        <div className="grid gap-2">
          <Button
            size="lg"
            className="w-full"
            onClick={() => {
              approve.mutate()
            }}
            aria-describedby={ready ? undefined : hintId}
            disabled={!ready || deny.isPending}
            busy={approve.isPending}
          >
            {approve.isPending ? 'Approving…' : 'Approve'}
          </Button>
          {!ready && (
            <p id={hintId} className="text-center text-sm text-muted-foreground">
              {teamId === ''
                ? 'Pick a team and tick the box to approve.'
                : 'Tick the box above to approve.'}
            </p>
          )}
          <Button
            variant="outline"
            size="lg"
            className="w-full"
            onClick={() => {
              deny.mutate()
            }}
            disabled={approve.isPending}
            busy={deny.isPending}
          >
            {deny.isPending ? 'Denying…' : 'Deny'}
          </Button>
        </div>
      </div>
    </FocusedLayout>
  )
}

/**
 * Not a builder on an approved team: say why, per team, and the way forward (the team page,
 * where leaders mark builders), rather than a dead end with only Deny.
 */
function NotABuilder({
  code,
  request,
  error,
  denying,
  onDeny,
  onBack,
}: {
  code: string
  request: DeviceRequest
  error: unknown
  denying: boolean
  onDeny: () => void
  onBack: () => void
}) {
  return (
    <FocusedLayout
      title="This computer can't connect yet"
      description="Only builders on an approved team can connect Claude Code."
    >
      {error !== null && error !== undefined && (
        <Alert variant="destructive" role="alert" icon>
          <AlertTitle>{deviceErrorMessage(error)}</AlertTitle>
        </Alert>
      )}
      <Card className="grid gap-4 p-card">
        <h2 className="type-h3 text-foreground">What to do</h2>
        {request.blocked.length === 0 ? (
          <p className="text-[0.9375rem] leading-6">
            You're not on a team yet. Join or register a team, and mark yourself as a builder.
          </p>
        ) : (
          <ul className="grid gap-3">
            {request.blocked.map((b) => (
              <li key={b.team_id} className="grid gap-1 border-l-2 pl-3 text-[0.9375rem] leading-6">
                <span>{blockedText(b)}</span>
                {b.reason !== 'event_over' && (
                  <Link
                    to={`/teams/${b.team_id}`}
                    className={cn(
                      'w-fit rounded-sm text-sm text-link underline underline-offset-4',
                      focusRing,
                    )}
                  >
                    Open {b.team_name}'s team page
                  </Link>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>
      <div className="grid gap-2">
        <Button asChild size="lg" className="w-full">
          <Link to="/teams">Go to your teams</Link>
        </Button>
        <Button variant="outline" size="lg" className="w-full" onClick={onDeny} busy={denying}>
          {denying ? 'Denying…' : 'Deny this sign-in'}
        </Button>
        <Button variant="ghost" className="w-full" onClick={onBack}>
          Use another code
        </Button>
      </div>
      <details className="text-sm text-muted-foreground">
        <summary className={cn('w-fit cursor-pointer rounded-sm', focusRing)}>
          Which sign-in is this?
        </summary>
        <div className="mt-3">
          <RequestCard code={code} request={request} />
        </div>
      </details>
    </FocusedLayout>
  )
}

function Done({ outcome }: { outcome: Outcome }) {
  const { decision, teamId } = outcome
  if (decision.status === 'approved') {
    return (
      <FocusedLayout>
        <EndIcon tone="success">
          <CircleCheckIcon />
        </EndIcon>
        <div className="grid gap-2">
          <h1 className="type-h1 text-foreground">You're connected</h1>
          <p className="text-[0.9375rem] leading-6 text-muted-foreground">
            You can go back to your terminal: Creator is signing in to{' '}
            <strong className="text-foreground">{decision.team_name}</strong> ({decision.event_name}
            ).
          </p>
        </div>
        <Card className="grid gap-3 p-card">
          <p className="flex items-center gap-2 text-sm font-medium text-foreground">
            <TerminalIcon aria-hidden="true" className="size-4 text-muted-foreground" />
            To check, run this in your terminal
          </p>
          <CopyField value="creator whoami" label="Command to check the sign-in" />
        </Card>
        <div className="grid gap-2">
          <Button asChild size="lg" className="w-full">
            <Link to={teamId ? `/teams/${teamId}` : '/teams'}>Go to your team page</Link>
          </Button>
          <p className="text-center text-sm text-muted-foreground">You can close this page.</p>
        </div>
      </FocusedLayout>
    )
  }
  return (
    <FocusedLayout>
      <EndIcon tone="muted">
        <CircleXIcon />
      </EndIcon>
      <div className="grid gap-2">
        <h1 className="type-h1 text-foreground">Sign-in denied</h1>
        <p className="text-[0.9375rem] leading-6 text-muted-foreground">
          Nothing was connected. If you meant to sign in, run this in your terminal again:
        </p>
      </div>
      <CopyField value="creator login" label="Command to sign in again" />
      <Button asChild variant="outline" size="lg" className="w-full">
        <Link to="/teams">Go to your teams</Link>
      </Button>
    </FocusedLayout>
  )
}

function EndIcon({ tone, children }: { tone: 'success' | 'muted'; children: ReactNode }) {
  return (
    <div
      aria-hidden="true"
      className={cn(
        'flex size-12 items-center justify-center rounded-lg border [&_svg]:size-6',
        tone === 'success'
          ? 'border-success-border bg-success-subtle text-success-subtle-foreground'
          : 'bg-subtle text-muted-foreground',
      )}
    >
      {children}
    </div>
  )
}
