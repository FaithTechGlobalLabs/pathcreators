import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { KeyRoundIcon, LockIcon, UserRoundPlusIcon } from 'lucide-react'
import { useState, type ComponentProps, type SubmitEvent } from 'react'
import { Link, useNavigate } from 'react-router'

import { SIGN_IN_PATH } from '../../app/auth/paths'
import { ApiError, useCurrentUser } from '../../app/auth/session'
import { cn } from '../../components/cn'
import { Alert, AlertDescription } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { ErrorState } from '../../components/ui/error-state'
import { ErrorSummary, type FieldError } from '../../components/ui/error-summary'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { PasswordInput } from '../../components/ui/password-input'
import { Skeleton, SkeletonText } from '../../components/ui/skeleton'
import { focusRing } from '../../components/ui/styles'
import { toast } from '../../components/ui/toast'
import { afterSignIn } from '../auth/api'
import { AuthHeading, AuthLayout } from '../auth/AuthLayout'
import {
  acceptInvite,
  inviteErrorMessage,
  passwordProblem,
  previewInvite,
  takeTokenFromUrl,
  type InvitePreview,
} from './api'

const linkClass = cn('rounded-sm text-link underline underline-offset-4', focusRing)

/** The token is in the URL fragment; this keeps it out of any Referer header too. */
const noReferrer = <meta name="referrer" content="no-referrer" />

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

  if (token === null) return <BrokenLink reason="incomplete" />
  if (preview.isError) {
    const code = preview.error instanceof ApiError ? preview.error.code : null
    if (code === 'invalid_invite') return <BrokenLink reason="used" />
    return (
      <AuthLayout>
        {noReferrer}
        <ErrorState
          className="py-0"
          title="We couldn't check your link"
          reason={<p role="alert">{inviteErrorMessage(preview.error)}</p>}
          primaryAction={
            <Button
              onClick={() => {
                void preview.refetch()
              }}
            >
              Try again
            </Button>
          }
        />
      </AuthLayout>
    )
  }
  if (!preview.data) {
    return (
      <AuthLayout>
        {noReferrer}
        <AuthHeading title="Set up your account" />
        <div aria-busy="true" className="grid gap-5">
          <p role="status" className="sr-only">
            Checking your link…
          </p>
          <Skeleton className="h-16 w-full rounded-lg" />
          <SkeletonText lines={2} />
          <Skeleton className="h-11 w-full rounded-lg" />
        </div>
      </AuthLayout>
    )
  }
  return <InviteForm token={token} preview={preview.data} />
}

/** A link that can't be used: say so plainly, who can help, and the way in for people with an account. */
function BrokenLink({ reason }: { reason: 'incomplete' | 'used' }) {
  return (
    <AuthLayout>
      {noReferrer}
      <ErrorState
        className="py-0"
        title="This link doesn't work"
        reason={
          <div className="grid gap-2">
            <p className="font-medium text-foreground">
              {reason === 'incomplete'
                ? 'This invite link is incomplete.'
                : 'This invite link has been used already, or it expired.'}
            </p>
            <p>
              {reason === 'incomplete'
                ? 'Copy the whole link from the message you were sent, and open it again.'
                : 'Each link works once. Ask the person who sent it to you for a new one.'}
            </p>
          </div>
        }
        primaryAction={
          <Button asChild>
            <Link to={SIGN_IN_PATH}>Sign in</Link>
          </Button>
        }
        secondaryAction={
          <span className="text-sm text-muted-foreground">if you already have an account.</span>
        }
      />
    </AuthLayout>
  )
}

/**
 * A read-only field with a lock: the address the invite link is for. Gets FormField's id and
 * ARIA props like an Input.
 */
function LockedInput({ className, ...props }: ComponentProps<typeof Input>) {
  return (
    <div className="relative">
      <Input
        readOnly
        className={cn('bg-subtle pr-10 text-muted-foreground', className)}
        {...props}
      />
      <LockIcon
        aria-hidden="true"
        className="pointer-events-none absolute top-1/2 right-3 size-4 -translate-y-1/2 text-muted-foreground"
      />
    </div>
  )
}

/** "a participant", "an event manager". */
function withArticle(label: string): string {
  const lower = label.toLowerCase()
  return `${/^[aeiou]/.test(lower) ? 'an' : 'a'} ${lower}`
}

/** Who you'll be once the link is used: the role and the event, in one sentence. */
function JoiningAs({ preview }: { preview: InvitePreview }) {
  const role = preview.role_label ? withArticle(preview.role_label) : null
  const event = preview.event_name
  let sentence
  if (preview.purpose === 'reset') {
    sentence = (
      <>
        For <strong className="font-medium text-foreground">{preview.email}</strong>. You'll be
        signed out on your other devices.
      </>
    )
  } else if (role) {
    sentence = event ? (
      <>
        You're joining <strong className="font-medium text-foreground">{event}</strong> as{' '}
        <strong className="font-medium text-foreground">{role}</strong>.
      </>
    ) : (
      <>
        You're joining as <strong className="font-medium text-foreground">{role}</strong>
        {preview.role === 'event-manager' ? ' for every event' : ''}.
      </>
    )
  } else {
    sentence = <>You've been invited to PathCreators{event ? ` for ${event}` : ''}.</>
  }
  const Icon = preview.purpose === 'reset' ? KeyRoundIcon : UserRoundPlusIcon
  return (
    <div data-testid="invite-context" className="flex gap-3 rounded-lg border bg-subtle p-4">
      <Icon aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
      <div className="grid gap-1 text-sm">
        <p className="text-foreground">{sentence}</p>
        <p className="text-muted-foreground">
          This link works once, until{' '}
          {new Date(preview.expires_at).toLocaleString(undefined, {
            dateStyle: 'medium',
            timeStyle: 'short',
          })}
          .
        </p>
      </div>
    </div>
  )
}

/**
 * The policy in the API's words, minus a leading "At least 12 characters." that the strength
 * meter under the field already says.
 */
function withoutLength(rules: string): string | undefined {
  return rules.replace(/^At least \d+ characters\.\s*/i, '') || undefined
}

type Field = 'name' | 'email' | 'password'
type Problems = Partial<Record<Field, string>>

const IDS: Record<Field, string> = {
  name: 'invite-name',
  email: 'invite-email',
  password: 'invite-password',
}
const ORDER: readonly Field[] = ['name', 'email', 'password']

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
  return problems
}

/**
 * One password field with the eye toggle and a strength meter: no "type it again", since the
 * password can be shown (S-05). The API checks the policy again, plus the common-password list.
 */
function InviteForm({ token, preview }: { token: string; preview: InvitePreview }) {
  const client = useQueryClient()
  const navigate = useNavigate()
  const current = useCurrentUser()
  const setup = preview.purpose === 'setup'
  const [values, setValues] = useState<Record<Field, string>>({
    name: '',
    email: preview.email ?? '',
    password: '',
  })
  const [problems, setProblems] = useState<Problems>({})
  const [submitted, setSubmitted] = useState(false)
  const [general, setGeneral] = useState<string | null>(null)
  const [exists, setExists] = useState(false)

  const focusFirst = (found: Problems) => {
    const first = ORDER.find((field) => found[field])
    const input = first ? document.getElementById(IDS[first]) : null
    if (input && document.activeElement !== input) input.focus()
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
      if (setup) {
        toast.success('Your account is ready', {
          description: `Welcome to PathCreators, ${values.name.trim()}.`,
        })
      } else {
        toast.success('Password saved', { description: "You're signed in." })
      }
      // A participant invite puts you on no team: home then says what to do next (#19).
      const welcome =
        preview.purpose !== 'reset' && preview.role === 'participant'
          ? { welcome: { event: preview.event_name ?? null } }
          : {}
      void navigate('/', { replace: true, state: { ...afterSignIn(result), ...welcome } })
    },
    onError: (error) => {
      if (error instanceof ApiError && error.code === 'invalid_invite') {
        void client.invalidateQueries({ queryKey: ['invites', 'preview', token] })
        return
      }
      const fields: Problems = {}
      if (error instanceof ApiError) {
        for (const field of ORDER) {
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

  const summary: FieldError[] = ORDER.flatMap((field) => {
    const message = problems[field]
    return message ? [{ fieldId: IDS[field], message }] : []
  })

  return (
    <AuthLayout>
      {noReferrer}
      <AuthHeading
        title={setup ? 'Set up your account' : 'Choose a new password'}
        description={
          setup
            ? "Choose your name and a password. You'll use them to sign in."
            : "Choose a new password. You'll use it to sign in from now on."
        }
      />
      <JoiningAs preview={preview} />
      {current && (
        <Alert variant="info" icon>
          <AlertDescription>
            You're signed in as <strong>{current.display_name}</strong>. Finishing this signs this
            browser in to {setup ? 'the new account' : 'that account'} instead.
          </AlertDescription>
        </Alert>
      )}
      {general && (
        <Alert variant="destructive" role="alert" icon>
          <AlertDescription>{general}</AlertDescription>
        </Alert>
      )}
      {/* Several problems at once: a list linking to each (each field also says its own). */}
      {summary.length > 1 && <ErrorSummary errors={summary} focusOnMount={false} />}
      <form noValidate onSubmit={submit} className="grid gap-4">
        {setup && (
          <FormField label="Your name" error={problems.name}>
            <Input
              id={IDS.name}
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
          {preview.email ? (
            <LockedInput
              id={IDS.email}
              type="email"
              name="email"
              autoComplete={setup ? 'email' : 'username'}
              value={values.email}
            />
          ) : (
            <Input
              id={IDS.email}
              type="email"
              name="email"
              autoComplete="email"
              inputMode="email"
              value={values.email}
              onChange={(event) => {
                update('email', event.target.value)
              }}
            />
          )}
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
          description={withoutLength(preview.password_rules)}
          error={problems.password}
        >
          <PasswordInput
            id={IDS.password}
            name="new-password"
            autoComplete="new-password"
            strength={{ min: preview.password_min_length }}
            value={values.password}
            onChange={(event) => {
              update('password', event.target.value)
            }}
          />
        </FormField>
        <Button type="submit" size="lg" className="mt-2 w-full" busy={accept.isPending}>
          {accept.isPending
            ? setup
              ? 'Setting up…'
              : 'Saving…'
            : setup
              ? 'Set up my account'
              : 'Save and sign in'}
        </Button>
      </form>
    </AuthLayout>
  )
}
