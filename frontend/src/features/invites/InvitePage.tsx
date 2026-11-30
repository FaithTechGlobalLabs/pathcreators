import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState, type SubmitEvent } from 'react'
import { Link, useNavigate } from 'react-router'

import { SIGN_IN_PATH } from '../../app/auth/paths'
import { ApiError, useCurrentUser } from '../../app/auth/session'
import { cn } from '../../components/cn'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { focusRing } from '../../components/ui/styles'
import { afterSignIn } from '../auth/api'
import {
  acceptInvite,
  confirmProblem,
  inviteErrorMessage,
  passwordProblem,
  previewInvite,
  takeTokenFromUrl,
  type InvitePreview,
} from './api'
import { ShowPassword } from './ShowPassword'

const linkClass = cn('rounded-sm text-link underline underline-offset-4', focusRing)

/**
 * Where an invite link lands (`/invite#token=…`). The token is in the URL fragment, so it never
 * reaches a server log or a Referer header; the page takes it out of the address bar at once.
 * It asks the API what the link is for (that uses nothing), then shows "Set up your account"
 * (name, email, password) or "Choose a new password". Pressing the button uses the link and
 * signs the person in.
 */
export function InvitePage() {
  const [token] = useState(takeTokenFromUrl)
  const client = useQueryClient()
  const preview = useQuery({
    queryKey: ['invites', 'preview', token],
    queryFn: () => previewInvite(client, token ?? ''),
    enabled: token !== null,
    retry: false,
    staleTime: Infinity,
    gcTime: 0,
  })

  if (token === null) {
    return <BrokenLink reason="incomplete" />
  }
  if (preview.isError) {
    const code = preview.error instanceof ApiError ? preview.error.code : null
    return code === 'invalid_invite' ? (
      <BrokenLink reason="used" />
    ) : (
      <section className="mx-auto max-w-md space-y-6">
        <meta name="referrer" content="no-referrer" />
        <h1 className="text-2xl">Set up your account</h1>
        <Alert variant="destructive" role="alert">
          <AlertTitle>We couldn't check your link.</AlertTitle>
          <AlertDescription>{inviteErrorMessage(preview.error)}</AlertDescription>
        </Alert>
        <Button
          variant="outline"
          onClick={() => {
            void preview.refetch()
          }}
        >
          Try again
        </Button>
      </section>
    )
  }
  if (!preview.data) {
    return (
      <section className="mx-auto max-w-md space-y-6">
        <meta name="referrer" content="no-referrer" />
        <h1 className="text-2xl">Set up your account</h1>
        <p role="status" className="text-muted-foreground">
          Checking your link…
        </p>
      </section>
    )
  }
  return <InviteForm token={token} preview={preview.data} />
}

/** A link that can't be used: say so plainly, and who can help. */
function BrokenLink({ reason }: { reason: 'incomplete' | 'used' }) {
  return (
    <section className="mx-auto max-w-md space-y-6">
      <meta name="referrer" content="no-referrer" />
      <h1 className="text-2xl">This link doesn't work</h1>
      <Alert variant="destructive" role="alert">
        <AlertTitle>
          {reason === 'incomplete'
            ? 'This invite link is incomplete.'
            : 'This invite link has been used already, or it expired.'}
        </AlertTitle>
        <AlertDescription>
          <p>
            {reason === 'incomplete'
              ? 'Copy the whole link from the message you were sent, and open it again.'
              : 'Each link works once. Ask the person who sent it to you for a new one.'}
          </p>
        </AlertDescription>
      </Alert>
      <p>
        Already have an account?{' '}
        <Link to={SIGN_IN_PATH} className={linkClass}>
          Sign in
        </Link>
      </p>
    </section>
  )
}

type Field = 'name' | 'email' | 'password' | 'confirm'
type Problems = Partial<Record<Field, string>>

function check(
  values: Record<Field, string>,
  preview: InvitePreview,
  needsName: boolean,
): Problems {
  const email = preview.email ?? values.email.trim()
  const rules = { min: preview.password_min_length, max: preview.password_max_length }
  const problems: Problems = {}
  if (needsName && !values.name.trim()) {
    problems.name = 'Add your name, so your team knows who you are.'
  }
  if (!preview.email && !email.includes('@')) {
    problems.email = 'Enter your email address, like maya@example.org.'
  }
  const password = passwordProblem(values.password, email, rules)
  if (password) problems.password = password
  else {
    const confirm = confirmProblem(values.password, values.confirm)
    if (confirm) problems.confirm = confirm
  }
  return problems
}

const ORDER: readonly Field[] = ['name', 'email', 'password', 'confirm']

function InviteForm({ token, preview }: { token: string; preview: InvitePreview }) {
  const client = useQueryClient()
  const navigate = useNavigate()
  const current = useCurrentUser()
  const setup = preview.purpose === 'setup'
  const [values, setValues] = useState<Record<Field, string>>({
    name: '',
    email: preview.email ?? '',
    password: '',
    confirm: '',
  })
  const [problems, setProblems] = useState<Problems>({})
  const [submitted, setSubmitted] = useState(false)
  const [shown, setShown] = useState(false)
  const [general, setGeneral] = useState<string | null>(null)
  const [exists, setExists] = useState(false)
  const nameRef = useRef<HTMLInputElement>(null)
  const emailRef = useRef<HTMLInputElement>(null)
  const passwordRef = useRef<HTMLInputElement>(null)
  const confirmRef = useRef<HTMLInputElement>(null)

  const focusFirst = (found: Problems) => {
    const first = ORDER.find((field) => found[field])
    const input = {
      name: nameRef,
      email: emailRef,
      password: passwordRef,
      confirm: confirmRef,
    }[first ?? 'name'].current
    if (first && input && document.activeElement !== input) input.focus()
  }

  const accept = useMutation({
    mutationFn: () =>
      acceptInvite(client, {
        token,
        name: setup ? values.name.trim() : null,
        email: setup && !preview.email ? values.email.trim() : null,
        password: values.password,
      }),
    onSuccess: (result) => {
      void navigate('/', { replace: true, state: afterSignIn(result) })
    },
    onError: (error) => {
      if (error instanceof ApiError && error.code === 'invalid_invite') {
        void client.invalidateQueries({ queryKey: ['invites', 'preview', token] })
        return
      }
      const fields: Problems = {}
      if (error instanceof ApiError) {
        for (const field of ['name', 'email', 'password'] as const) {
          if (error.fields[field]) fields[field] = error.fields[field]
        }
        if (error.code === 'account_exists') fields.email = inviteErrorMessage(error)
      }
      setExists(error instanceof ApiError && error.code === 'account_exists')
      if (Object.keys(fields).length) {
        setProblems(fields)
        setGeneral(null)
        focusFirst(fields)
      } else {
        setGeneral(inviteErrorMessage(error))
      }
    },
  })

  const update = (field: Field, value: string) => {
    const next = { ...values, [field]: value }
    setValues(next)
    // After a first try, errors follow what is typed (and clear once it's right).
    if (submitted) setProblems(check(next, preview, setup))
  }

  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault()
    setSubmitted(true)
    setGeneral(null)
    setExists(false)
    const found = check(values, preview, setup)
    setProblems(found)
    if (Object.keys(found).length) {
      focusFirst(found)
      return
    }
    accept.mutate()
  }

  const passwordIds = 'invite-password invite-confirm'
  return (
    <section className="mx-auto max-w-md space-y-6">
      <meta name="referrer" content="no-referrer" />
      <div className="space-y-2">
        <h1 className="text-2xl">{setup ? 'Set up your account' : 'Choose a new password'}</h1>
        <p className="text-muted-foreground">
          {setup ? (
            <>
              You've been invited to PathCreators
              {preview.role === 'event-manager' ? (
                <>
                  {' '}
                  as an <strong>event manager</strong>
                  {preview.event_name ? <> for {preview.event_name}</> : <> for every event</>}
                </>
              ) : preview.event_name ? (
                <> for {preview.event_name}</>
              ) : null}
              . Choose your name and a password. You'll use them to sign in.
            </>
          ) : (
            <>
              Choose a new password for <strong>{preview.email}</strong>. You'll be signed out on
              your other devices.
            </>
          )}
        </p>
        <p className="text-sm text-muted-foreground">
          This link works once, until{' '}
          {new Date(preview.expires_at).toLocaleString(undefined, {
            dateStyle: 'medium',
            timeStyle: 'short',
          })}
          .
        </p>
      </div>
      {current && (
        <Alert variant="info">
          <AlertDescription>
            You're signed in as <strong>{current.display_name}</strong>. Finishing this signs this
            browser in to {setup ? 'the new account' : 'that account'} instead.
          </AlertDescription>
        </Alert>
      )}
      {general && (
        <Alert variant="destructive" role="alert">
          <AlertDescription>{general}</AlertDescription>
        </Alert>
      )}
      <form noValidate onSubmit={submit} className="space-y-4">
        {setup && (
          <FormField label="Your name" error={problems.name}>
            <Input
              ref={nameRef}
              name="name"
              autoComplete="name"
              maxLength={100}
              value={values.name}
              onChange={(event) => {
                update('name', event.target.value)
              }}
            />
          </FormField>
        )}
        <FormField
          label="Email address"
          description={
            preview.email
              ? setup
                ? 'This link is for this address only.'
                : 'The address you sign in with.'
              : 'You sign in with this address.'
          }
          error={problems.email}
        >
          <Input
            ref={emailRef}
            type="email"
            name="email"
            autoComplete={setup ? 'email' : 'username'}
            inputMode="email"
            readOnly={Boolean(preview.email)}
            className={cn(preview.email && 'bg-muted text-muted-foreground')}
            value={values.email}
            onChange={(event) => {
              update('email', event.target.value)
            }}
          />
        </FormField>
        {exists && (
          <p className="text-sm">
            <Link to={SIGN_IN_PATH} className={linkClass}>
              Sign in instead
            </Link>
          </p>
        )}
        <FormField
          label={setup ? 'Password' : 'New password'}
          description={preview.password_rules}
          error={problems.password}
        >
          <Input
            ref={passwordRef}
            id="invite-password"
            type={shown ? 'text' : 'password'}
            name="new-password"
            autoComplete="new-password"
            autoCapitalize="none"
            spellCheck={false}
            value={values.password}
            onChange={(event) => {
              update('password', event.target.value)
            }}
          />
        </FormField>
        <FormField label="Type the password again" error={problems.confirm}>
          <Input
            ref={confirmRef}
            id="invite-confirm"
            type={shown ? 'text' : 'password'}
            name="confirm-password"
            autoComplete="new-password"
            autoCapitalize="none"
            spellCheck={false}
            value={values.confirm}
            onChange={(event) => {
              update('confirm', event.target.value)
            }}
          />
        </FormField>
        <ShowPassword shown={shown} onChange={setShown} controls={passwordIds} />
        <Button type="submit" size="lg" busy={accept.isPending}>
          {accept.isPending
            ? setup
              ? 'Setting up…'
              : 'Saving…'
            : setup
              ? 'Set up my account'
              : 'Save and sign in'}
        </Button>
      </form>
    </section>
  )
}
