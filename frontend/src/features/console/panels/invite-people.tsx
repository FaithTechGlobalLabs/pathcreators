import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useId, useRef, useState, type SubmitEvent } from 'react'

import { LinkIcon } from 'lucide-react'

import { ApiError, useCurrentUser } from '../../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../../components/ui/alert'
import { Badge } from '../../../components/ui/badge'
import { Button } from '../../../components/ui/button'
import { ConfirmButton } from '../../../components/ui/confirm-dialog'
import { CopyButton } from '../../../components/ui/copy-button'
import { EmptyState } from '../../../components/ui/empty-state'
import { FormField } from '../../../components/ui/form-field'
import { Input } from '../../../components/ui/input'
import { SettingsSection } from '../../../components/ui/settings-section'
import { SkeletonText } from '../../../components/ui/skeleton'
import { inputClasses } from '../../../components/ui/styles'
import { useChosenEvent } from '../layout/console-event'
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
 * - Admins can make a password reset link for an existing account; event managers for the
 *   participants of the console's event (#18).
 */
function formatWhen(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

function InvitePeople() {
  const user = useCurrentUser()
  const isAdmin = user?.roles.includes('admin') ?? false
  return (
    <div className="grid">
      <SettingsSection
        title="Make invite links"
        description="A link someone opens to set up their PathCreators account with a password. Each link works once. Send each person their own link, privately."
      >
        <MakeLinks isAdmin={isAdmin} />
      </SettingsSection>
      <SettingsSection
        title="Open links"
        description="Links nobody has used yet. We never show a link again after it is made; revoke one you lost, then make a new one."
      >
        <OpenLinks />
      </SettingsSection>
      <SettingsSection
        title="Reset someone's password"
        description={
          isAdmin
            ? 'They choose a new password with the link. Only the newest reset link works.'
            : 'For participants of this event. They choose a new password with the link. Only the newest reset link works.'
        }
      >
        <ResetLink isAdmin={isAdmin} />
      </SettingsSection>
    </div>
  )
}

function CopyLink({ link, label }: { link: MadeLink; label: string }) {
  const id = useId()
  return (
    <li className="grid gap-1.5">
      <label htmlFor={`${id}-url`} className="text-sm font-medium">
        {label}
      </label>
      <div className="flex items-center gap-2">
        <Input
          id={`${id}-url`}
          readOnly
          value={link.url}
          data-testid="invite-url"
          aria-describedby={`${id}-until`}
          className="font-mono text-[0.8125rem]"
          onFocus={(event) => {
            event.currentTarget.select()
          }}
        />
        <CopyButton
          value={link.url}
          label="Copy link"
          showLabel
          variant="outline"
          copiedMessage="Copied. Paste it into a private message to them."
        />
      </div>
      <p id={`${id}-until`} className="text-sm text-muted-foreground">
        Works once, until {formatWhen(link.expires_at)}.
      </p>
    </li>
  )
}

function linkLabel(link: MadeLink, index: number, total: number): string {
  const who = link.email ? `for ${link.email}` : 'for anyone you hand it to'
  return total > 1 ? `Link ${String(index + 1)} of ${String(total)}, ${who}` : `Link ${who}`
}

function MadeLinks({ links, onDone }: { links: MadeLink[]; onDone: () => void }) {
  return (
    <div className="grid gap-4" data-testid="made-links">
      <Alert variant="info" icon>
        <AlertTitle>Copy {links.length === 1 ? 'this link' : 'these links'} now.</AlertTitle>
        <AlertDescription>
          We only show them once: PathCreators keeps a scrambled copy, not the link. If you lose
          one, revoke it and make a new one.
        </AlertDescription>
      </Alert>
      <ul className="grid gap-4" aria-label="New invite links">
        {links.map((link, index) => (
          <CopyLink key={link.id} link={link} label={linkLabel(link, index, links.length)} />
        ))}
      </ul>
      <div>
        <Button onClick={onDone}>I've copied them</Button>
      </div>
    </div>
  )
}

type Audience = 'someone' | 'anyone'
type Problems = Partial<Record<'email' | 'count' | 'event_id' | 'role' | 'days', string>>

function MakeLinks({ isAdmin }: { isAdmin: boolean }) {
  const client = useQueryClient()
  const current = useChosenEvent()
  const ids = { audience: useId(), role: useId(), scope: useId(), days: useId() }
  const [role, setRole] = useState<'participant' | 'event-manager'>('participant')
  const [audience, setAudience] = useState<Audience>('someone')
  // The console's event (C-06: one picker, in the page header); admins may also make links
  // for no particular event (participants) or every event (event managers).
  const [forEvent, setForEvent] = useState(true)
  const [email, setEmail] = useState('')
  const [days, setDays] = useState(7)
  const [count, setCount] = useState('1')
  const [problems, setProblems] = useState<Problems>({})
  const [general, setGeneral] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [made, setMade] = useState<MadeLink[] | null>(null)
  const emailInput = useRef<HTMLInputElement>(null)
  const countInput = useRef<HTMLInputElement>(null)

  const chosenEvent = !isAdmin || forEvent ? current.id : 'none'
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
    setPending(true)
    try {
      const links = await makeInvites(client, {
        role,
        event_id: chosenEvent === 'none' ? null : chosenEvent,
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
        if (fields.event_id) setGeneral(fields.event_id)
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
    <form noValidate className="grid gap-5" onSubmit={(e) => void submit(e)}>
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
      {isAdmin ? (
        <fieldset className="grid gap-2">
          <legend className="mb-2 text-sm font-medium">Event</legend>
          <label className="flex items-start gap-2">
            <input
              type="radio"
              name={ids.scope}
              className="mt-1 size-4"
              checked={forEvent}
              onChange={() => {
                setForEvent(true)
              }}
            />
            <span>{current.name}</span>
          </label>
          <label className="flex items-start gap-2">
            <input
              type="radio"
              name={ids.scope}
              className="mt-1 size-4"
              checked={!forEvent}
              onChange={() => {
                setForEvent(false)
              }}
            />
            <span>{noEventLabel}</span>
          </label>
        </fieldset>
      ) : (
        <p className="text-sm">
          <span className="text-muted-foreground">For </span>
          <span className="font-medium">{current.name}</span>
          <span className="text-muted-foreground"> (change the event at the top of the page)</span>
        </p>
      )}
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
      <div className="-mx-6 -mb-6 flex justify-end border-t bg-subtle px-6 py-3">
        <Button type="submit" busy={pending}>
          <LinkIcon aria-hidden="true" />
          {pending ? 'Making…' : locked ? 'Make the link' : 'Make links'}
        </Button>
      </div>
    </form>
  )
}

function who(link: InviteLink): string {
  return link.email ?? 'Anyone with the link'
}

function where(link: InviteLink): string {
  return link.event_name ?? (link.role === 'event-manager' ? 'every event' : 'no event')
}

function OpenLinks() {
  const client = useQueryClient()
  const list = useQuery({ queryKey: invitesKey(undefined), queryFn: () => listInvites(undefined) })
  const links = (list.data?.links ?? []).filter((l) => l.purpose === 'setup')
  if (list.isPending) {
    return (
      <div aria-busy="true">
        <p role="status" className="sr-only">
          Loading links…
        </p>
        <SkeletonText lines={3} />
      </div>
    )
  }
  if (list.isError) {
    return (
      <p role="alert" className="text-sm font-medium text-destructive">
        We couldn't load the links. {inviteProblem(list.error)}
      </p>
    )
  }
  if (links.length === 0) {
    return (
      <EmptyState
        icon={<LinkIcon />}
        headingLevel={3}
        title="No open links"
        description="Links you make show here until someone uses them."
        className="border-0 p-4"
      />
    )
  }
  return (
    <ul className="-m-2 grid divide-y" aria-label="Open invite links">
      {links.map((link) => (
        <li key={link.id} className="flex flex-wrap items-center justify-between gap-3 p-2 py-3">
          <span className="grid min-w-0 gap-0.5">
            <span className="flex flex-wrap items-center gap-2">
              <span className="font-medium break-all">{who(link)}</span>
              <Badge variant="neutral">{link.role_label ?? 'Participant'}</Badge>
            </span>
            <span className="text-sm text-muted-foreground">
              <span className="sr-only">
                {who(link)}: {link.role_label ?? 'Participant'}, {where(link)}.{' '}
              </span>
              <span aria-hidden="true">{where(link)} · </span>
              Works until {formatWhen(link.expires_at)}
              {link.created_by_name ? `, made by ${link.created_by_name}` : ''}
            </span>
          </span>
          <ConfirmButton
            label="Revoke"
            accessibleLabel={`Revoke the link for ${link.email ?? 'anyone'}, made ${formatWhen(link.created_at)}`}
            title="Revoke this link?"
            description="It stops working at once. Anyone who already set up an account with it keeps that account."
            impact={`${who(link)} can't use it to set up an account any more.`}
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
  )
}

function ResetLink({ isAdmin }: { isAdmin: boolean }) {
  const client = useQueryClient()
  const current = useChosenEvent()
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
      setMade(await makeResetLink(client, email.trim(), isAdmin ? undefined : current.id))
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
    <div className="grid gap-3">
      {made ? (
        <div className="grid gap-4">
          <Alert variant="info" icon>
            <AlertTitle>Copy this link now.</AlertTitle>
            <AlertDescription>
              We only show it once. It works once, for 24 hours, and signs them out everywhere else.
              Send it to them privately.
            </AlertDescription>
          </Alert>
          <ul className="grid gap-3" aria-label="New reset link">
            <CopyLink link={made} label={`Reset link for ${made.email ?? ''}`} />
          </ul>
          <div>
            <Button
              onClick={() => {
                setMade(null)
              }}
            >
              I've copied it
            </Button>
          </div>
        </div>
      ) : (
        <form noValidate className="grid gap-3" onSubmit={(e) => void submit(e)}>
          <FormField label="The email address they sign in with" error={problem}>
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
  order: 0,
  section: 'invites',
  Component: InvitePeople,
}
