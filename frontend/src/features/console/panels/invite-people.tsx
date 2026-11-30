import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useId, useRef, useState, type SubmitEvent } from 'react'

import { useCurrentUser } from '../../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../../components/ui/alert'
import { Button } from '../../../components/ui/button'
import { ConfirmButton } from '../../../components/ui/confirm-dialog'
import { FormField } from '../../../components/ui/form-field'
import { Input } from '../../../components/ui/input'
import { inputClasses } from '../../../components/ui/styles'
import { ApiError } from '../../../app/auth/session'
import { useConsoleEvent } from '../layout/console-event'
import type { ConsolePanel } from '../registry'
import {
  DAY_CHOICES,
  INVITES_KEY,
  inviteProblem,
  invitesKey,
  listInvites,
  makeInvites,
  makeResetLink,
  revokeInvite,
  type InviteLink,
  type MadeLink,
} from './_invite-people-api'

/**
 * Invite people (X-8): single-use links that let someone set up an account with a password.
 *
 * - Admins choose participant or event manager, an event (or none / every event), how long the
 *   links work and how many; event managers make participant links for the events they manage.
 * - "Someone specific" (the default) locks a link to their email address, so only they can use
 *   it; event-manager links always are. "Anyone you hand it to" makes unlocked links.
 * - A made link is shown once (only a hash is kept), with a copy button.
 * - Open links are listed (never their URLs) with Revoke.
 * - Admins can make a password reset link for an existing account.
 */
function formatWhen(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

function InvitePeople() {
  const user = useCurrentUser()
  const isAdmin = user?.roles.includes('admin') ?? false
  return (
    <div className="space-y-8">
      <p className="text-muted-foreground">
        Make a link someone opens to set up their PathCreators account with a password. Each link
        works once. Send each person their own link, privately.
      </p>
      <MakeLinks isAdmin={isAdmin} />
      <OpenLinks />
      {isAdmin && <ResetLink />}
    </div>
  )
}

function CopyLink({ link, label }: { link: MadeLink; label: string }) {
  const [copied, setCopied] = useState<string | null>(null)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(link.url)
      setCopied('Copied. Paste it into a private message to them.')
    } catch {
      setCopied('We couldn’t copy it for you. Select the link and copy it yourself.')
    }
  }
  return (
    <li className="space-y-2 rounded-lg border p-3">
      <FormField label={label} description={`Works once, until ${formatWhen(link.expires_at)}.`}>
        <Input
          readOnly
          value={link.url}
          data-testid="invite-url"
          onFocus={(event) => {
            event.currentTarget.select()
          }}
        />
      </FormField>
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="outline" size="sm" onClick={() => void copy()}>
          Copy link
        </Button>
        {copied && (
          <p role="status" className="text-sm">
            {copied}
          </p>
        )}
      </div>
    </li>
  )
}

function linkLabel(link: MadeLink, index: number, total: number): string {
  const who = link.email ? `for ${link.email}` : 'for anyone you hand it to'
  return total > 1 ? `Link ${String(index + 1)} of ${String(total)}, ${who}` : `Link ${who}`
}

function MadeLinks({ links, onDone }: { links: MadeLink[]; onDone: () => void }) {
  return (
    <div className="space-y-3" data-testid="made-links">
      <Alert variant="info">
        <AlertTitle>Copy {links.length === 1 ? 'this link' : 'these links'} now.</AlertTitle>
        <AlertDescription>
          We only show them once: PathCreators keeps a scrambled copy, not the link. If you lose
          one, revoke it and make a new one.
        </AlertDescription>
      </Alert>
      <ul className="grid gap-3" aria-label="New invite links">
        {links.map((link, index) => (
          <CopyLink key={link.id} link={link} label={linkLabel(link, index, links.length)} />
        ))}
      </ul>
      <Button variant="outline" size="sm" onClick={onDone}>
        I've copied them
      </Button>
    </div>
  )
}

type Audience = 'someone' | 'anyone'
type Problems = Partial<Record<'email' | 'count' | 'event_id' | 'role' | 'days', string>>

function MakeLinks({ isAdmin }: { isAdmin: boolean }) {
  const client = useQueryClient()
  const { event: current, events } = useConsoleEvent()
  const ids = { audience: useId(), role: useId(), event: useId(), days: useId() }
  const [role, setRole] = useState<'participant' | 'event-manager'>('participant')
  const [audience, setAudience] = useState<Audience>('someone')
  const [eventId, setEventId] = useState<string>('')
  const [email, setEmail] = useState('')
  const [days, setDays] = useState(7)
  const [count, setCount] = useState('1')
  const [problems, setProblems] = useState<Problems>({})
  const [general, setGeneral] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [made, setMade] = useState<MadeLink[] | null>(null)
  const emailInput = useRef<HTMLInputElement>(null)
  const countInput = useRef<HTMLInputElement>(null)

  // The console's chosen event, until the organiser picks another here.
  const chosenEvent = eventId || current?.id || ''
  const locked = audience === 'someone' || role === 'event-manager'

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault()
    const found: Problems = {}
    const howMany = locked ? 1 : Number(count)
    if (locked && !email.trim().includes('@')) {
      found.email = 'Add their email address, like maya@example.org.'
    }
    if (!locked && !(Number.isInteger(howMany) && howMany >= 1 && howMany <= 50)) {
      found.count = 'Make between 1 and 50 links at a time.'
    }
    if (!isAdmin && !chosenEvent) found.event_id = 'Choose the event the link is for.'
    setProblems(found)
    setGeneral(null)
    if (found.email) {
      emailInput.current?.focus()
      return
    }
    if (found.count) {
      countInput.current?.focus()
      return
    }
    if (found.event_id) return
    setPending(true)
    try {
      const links = await makeInvites(client, {
        role,
        event_id: chosenEvent === 'none' ? null : chosenEvent || null,
        email: locked ? email.trim() : null,
        days,
        count: howMany,
      })
      setMade(links)
      setEmail('')
      void client.invalidateQueries({ queryKey: INVITES_KEY })
    } catch (error) {
      const fields: Problems = error instanceof ApiError ? { ...error.fields } : {}
      if (Object.keys(fields).length) {
        setProblems(fields)
        if (fields.email) emailInput.current?.focus()
      } else setGeneral(inviteProblem(error))
    } finally {
      setPending(false)
    }
  }

  if (made) {
    return (
      <MadeLinks
        links={made}
        onDone={() => {
          setMade(null)
        }}
      />
    )
  }

  const noEventLabel = role === 'event-manager' ? 'Every event' : 'No particular event'
  return (
    <form noValidate className="grid max-w-xl gap-4" onSubmit={(e) => void submit(e)}>
      <h3 className="font-semibold">Make invite links</h3>
      {isAdmin && (
        <div className="grid gap-2">
          <label htmlFor={ids.role} className="text-sm font-medium">
            They join as
          </label>
          <select
            id={ids.role}
            className={inputClasses}
            value={role}
            onChange={(e) => {
              setRole(e.target.value === 'event-manager' ? 'event-manager' : 'participant')
            }}
          >
            <option value="participant">Participant</option>
            <option value="event-manager">Event manager</option>
          </select>
        </div>
      )}
      <fieldset className="grid gap-2">
        <legend className="mb-2 text-sm font-medium">Who is it for?</legend>
        <label className="flex items-start gap-2">
          <input
            type="radio"
            name={ids.audience}
            className="mt-1 size-4"
            checked={locked}
            onChange={() => {
              setAudience('someone')
            }}
          />
          <span>
            Someone specific (recommended)
            <span className="block text-sm text-muted-foreground">
              Locked to their email address: only they can use it.
            </span>
          </span>
        </label>
        <label className="flex items-start gap-2">
          <input
            type="radio"
            name={ids.audience}
            className="mt-1 size-4"
            checked={!locked}
            disabled={role === 'event-manager'}
            onChange={() => {
              setAudience('anyone')
            }}
          />
          <span>
            Anyone you hand it to
            <span className="block text-sm text-muted-foreground">
              {role === 'event-manager'
                ? 'Not for event managers: their links are always locked to an address.'
                : 'Whoever opens it first sets up an account. If they use someone else’s address, its owner takes the account back when they sign in by email.'}
            </span>
          </span>
        </label>
      </fieldset>
      {locked ? (
        <FormField label="Their email address" error={problems.email}>
          <Input
            ref={emailInput}
            type="email"
            autoComplete="off"
            value={email}
            onChange={(e) => {
              setEmail(e.target.value)
            }}
          />
        </FormField>
      ) : (
        <FormField
          label="How many links"
          description="One for each person, 50 at most."
          error={problems.count}
        >
          <Input
            ref={countInput}
            type="number"
            inputMode="numeric"
            min={1}
            max={50}
            className="max-w-32"
            value={count}
            onChange={(e) => {
              setCount(e.target.value)
            }}
          />
        </FormField>
      )}
      <div className="grid gap-2">
        <label htmlFor={ids.event} className="text-sm font-medium">
          Event
        </label>
        <select
          id={ids.event}
          className={inputClasses}
          value={chosenEvent}
          aria-invalid={problems.event_id ? true : undefined}
          onChange={(e) => {
            setEventId(e.target.value)
          }}
        >
          {isAdmin && <option value="none">{noEventLabel}</option>}
          {!isAdmin && !chosenEvent && <option value="">Choose an event</option>}
          {events.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </select>
        {problems.event_id && (
          <p role="alert" className="text-sm font-medium text-destructive">
            {problems.event_id}
          </p>
        )}
      </div>
      <div className="grid gap-2">
        <label htmlFor={ids.days} className="text-sm font-medium">
          The link works for
        </label>
        <select
          id={ids.days}
          className={inputClasses}
          value={days}
          onChange={(e) => {
            setDays(Number(e.target.value))
          }}
        >
          {DAY_CHOICES.map((d) => (
            <option key={d} value={d}>
              {d === 1 ? '1 day' : `${String(d)} days`}
            </option>
          ))}
        </select>
      </div>
      {general && (
        <Alert variant="destructive" role="alert">
          <AlertDescription>{general}</AlertDescription>
        </Alert>
      )}
      <div>
        <Button type="submit" busy={pending}>
          {pending ? 'Making…' : locked ? 'Make the link' : 'Make links'}
        </Button>
      </div>
    </form>
  )
}

function describe(link: InviteLink): string {
  const who = link.email ?? 'Anyone with the link'
  const where = link.event_name ?? (link.role === 'event-manager' ? 'every event' : 'no event')
  return `${who}: ${link.role_label ?? 'Participant'}, ${where}`
}

function OpenLinks() {
  const client = useQueryClient()
  const list = useQuery({ queryKey: invitesKey(undefined), queryFn: () => listInvites(undefined) })
  const links = (list.data?.links ?? []).filter((l) => l.purpose === 'setup')
  return (
    <div className="space-y-3">
      <h3 className="font-semibold">Open links</h3>
      {list.isPending && <p className="text-sm">Loading links…</p>}
      {list.isError && (
        <p role="alert" className="text-sm font-medium text-destructive">
          We couldn't load the links. {inviteProblem(list.error)}
        </p>
      )}
      {list.data && links.length === 0 && (
        <p className="text-sm text-muted-foreground">No open links. Links you make show here.</p>
      )}
      {links.length > 0 && (
        <ul className="grid gap-2" aria-label="Open invite links">
          {links.map((link) => (
            <li
              key={link.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg border p-3"
            >
              <span>
                {describe(link)}
                <span className="block text-sm text-muted-foreground">
                  Works until {formatWhen(link.expires_at)}
                  {link.created_by_name ? `, made by ${link.created_by_name}` : ''}
                </span>
              </span>
              <ConfirmButton
                label="Revoke"
                accessibleLabel={`Revoke the link for ${link.email ?? 'anyone'}, made ${formatWhen(link.created_at)}`}
                title="Revoke this link?"
                description="It stops working at once. Anyone who already set up an account with it keeps that account."
                confirmLabel="Revoke the link"
                pendingLabel="Revoking…"
                destructive
                describeError={inviteProblem}
                onConfirm={async () => {
                  await revokeInvite(client, link.id)
                  await client.invalidateQueries({ queryKey: INVITES_KEY })
                }}
              />
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function ResetLink() {
  const client = useQueryClient()
  const [email, setEmail] = useState('')
  const [problem, setProblem] = useState<string | undefined>()
  const [pending, setPending] = useState(false)
  const [made, setMade] = useState<MadeLink | null>(null)
  const input = useRef<HTMLInputElement>(null)

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!email.trim().includes('@')) {
      setProblem('Add the email address they sign in with.')
      input.current?.focus()
      return
    }
    setProblem(undefined)
    setPending(true)
    try {
      setMade(await makeResetLink(client, email.trim()))
      setEmail('')
    } catch (error) {
      setProblem(
        error instanceof ApiError && error.fields.email ? error.fields.email : inviteProblem(error),
      )
      input.current?.focus()
    } finally {
      setPending(false)
    }
  }

  return (
    <div className="max-w-xl space-y-3">
      <h3 className="font-semibold">Reset someone's password</h3>
      {made ? (
        <div className="space-y-3">
          <Alert variant="info">
            <AlertTitle>Copy this link now.</AlertTitle>
            <AlertDescription>
              We only show it once. It works once, for 24 hours, and signs them out everywhere else.
              Send it to them privately.
            </AlertDescription>
          </Alert>
          <ul className="grid gap-3" aria-label="New reset link">
            <CopyLink link={made} label={`Reset link for ${made.email ?? ''}`} />
          </ul>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              setMade(null)
            }}
          >
            I've copied it
          </Button>
        </div>
      ) : (
        <form noValidate className="grid gap-3" onSubmit={(e) => void submit(e)}>
          <FormField
            label="The email address they sign in with"
            description="They choose a new password with the link. Only the newest reset link works."
            error={problem}
          >
            <Input
              ref={input}
              type="email"
              autoComplete="off"
              value={email}
              onChange={(e) => {
                setEmail(e.target.value)
              }}
            />
          </FormField>
          <div>
            <Button type="submit" variant="outline" busy={pending}>
              {pending ? 'Making…' : 'Make a reset link'}
            </Button>
          </div>
        </form>
      )}
    </div>
  )
}

export const panel: ConsolePanel = {
  id: 'invite-people',
  title: 'Invite people',
  order: 90,
  wide: true,
  Component: InvitePeople,
}
