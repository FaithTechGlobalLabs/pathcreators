import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, type SubmitEvent } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router'

import { safeNext } from '../../app/auth/paths'
import { useSession } from '../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { OtpInput } from '../../components/ui/otp-input'
import {
  afterSignIn,
  CODE_PATTERN,
  cleanCode,
  devSignIn,
  errorCode,
  errorMessage,
  landingAfterSignIn,
  signInWithCode,
  startSignIn,
  type SignedIn,
} from './api'
import { AuthHeading, AuthLayout } from './AuthLayout'
import { SIGN_IN_EMAIL_ID, SignInMethods } from './SignInMethods'

const CODE_ID = 'sign-in-code'

function focusById(id: string) {
  document.getElementById(id)?.focus()
}

/** Sign in with just an email: enter it, then type the code from the email (or open its link). */
export function SignInPage() {
  const [params] = useSearchParams()
  const next = safeNext(params.get('next'))
  const location = useLocation()
  const signedOut = (location.state as { signedOut?: boolean } | null)?.signedOut === true
  const session = useSession()
  const navigate = useNavigate()
  const [sentTo, setSentTo] = useState<string | null>(null)

  const finish = (result: SignedIn) => {
    void navigate(landingAfterSignIn(result, safeNext(next ?? result.next)), {
      replace: true,
      state: afterSignIn(result),
    })
  }

  // Just signed out: the session cache catches up a moment after this page opens.
  if (!signedOut && session.data?.authenticated && session.data.user) {
    return (
      <AuthLayout>
        <AuthHeading
          title="You're signed in"
          description={
            <>
              You're signed in as{' '}
              <strong className="text-foreground">{session.data.user.display_name}</strong> (
              {session.data.user.email}).
            </>
          }
        />
        <Button asChild size="lg" className="w-full">
          <Link to={next ?? '/'}>Continue</Link>
        </Button>
      </AuthLayout>
    )
  }

  return (
    <AuthLayout>
      {signedOut && !sentTo && (
        <Alert variant="success" icon>
          <AlertTitle>You've signed out.</AlertTitle>
          <AlertDescription>See you next time.</AlertDescription>
        </Alert>
      )}
      {sentTo ? (
        <CodeStep
          email={sentTo}
          next={next}
          onDone={finish}
          onChangeEmail={() => {
            setSentTo(null)
          }}
        />
      ) : (
        <EmailStep next={next} onSent={setSentTo} />
      )}
      {session.data?.dev_login && <DevLogin onDone={finish} />}
    </AuthLayout>
  )
}

function EmailStep({ next, onSent }: { next: string | null; onSent: (email: string) => void }) {
  const client = useQueryClient()
  const [email, setEmail] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const start = useMutation({
    mutationFn: (address: string) => startSignIn(client, address, next),
    onSuccess: (_result, address) => {
      onSent(address)
    },
    onError: (error) => {
      setProblem(errorMessage(error))
      focusById(SIGN_IN_EMAIL_ID)
    },
  })

  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault()
    const address = email.trim()
    if (!address.includes('@')) {
      setProblem('Enter your email address, like maya@example.org.')
      focusById(SIGN_IN_EMAIL_ID)
      return
    }
    setProblem(null)
    start.mutate(address)
  }

  const emailForm = (
    <>
      <p className="text-sm text-muted-foreground">
        We'll email you a code and a link. Either one signs you in, no password needed.
      </p>
      <form noValidate onSubmit={submit} className="grid gap-4">
        <FormField label="Email address" error={problem}>
          <Input
            id={SIGN_IN_EMAIL_ID}
            type="email"
            name="email"
            autoComplete="email"
            inputMode="email"
            value={email}
            onChange={(event) => {
              setEmail(event.target.value)
            }}
          />
        </FormField>
        <Button type="submit" size="lg" className="w-full" busy={start.isPending}>
          {start.isPending ? 'Sending…' : 'Email me a code'}
        </Button>
      </form>
    </>
  )
  return (
    <>
      <AuthHeading
        title="Sign in to PathCreators"
        description="Your team's space at FaithTech events."
      />
      <SignInMethods next={next} emailForm={emailForm} />
    </>
  )
}

function CodeStep({
  email,
  next,
  onDone,
  onChangeEmail,
}: {
  email: string
  next: string | null
  onDone: (result: SignedIn) => void
  onChangeEmail: () => void
}) {
  const client = useQueryClient()
  const [code, setCode] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const [resent, setResent] = useState(false)

  const verify = useMutation({
    mutationFn: (value: string) => signInWithCode(client, email, value),
    onSuccess: onDone,
    onError: (error) => {
      setProblem(errorMessage(error))
      if (errorCode(error) !== 'too_many_attempts') focusById(CODE_ID)
    },
  })
  const resend = useMutation({
    mutationFn: () => startSignIn(client, email, next),
    onSuccess: () => {
      setResent(true)
      setProblem(null)
      setCode('')
      focusById(CODE_ID)
    },
    onError: (error) => {
      setProblem(errorMessage(error))
    },
  })

  const check = (raw: string) => {
    const value = cleanCode(raw)
    if (!CODE_PATTERN.test(value)) {
      setProblem('Enter the 6 digits from the email.')
      focusById(CODE_ID)
      return
    }
    setProblem(null)
    setResent(false)
    verify.mutate(value)
  }

  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault()
    check(code)
  }

  return (
    <>
      <AuthHeading
        title="Check your email"
        description={
          <>
            We sent a code and a link to <strong className="text-foreground">{email}</strong>. It
            can take a minute to arrive.
          </>
        }
      />
      {resent && (
        <Alert variant="info" icon>
          <AlertTitle>We sent a new email.</AlertTitle>
          <AlertDescription>Use the code from the newest one.</AlertDescription>
        </Alert>
      )}
      <form noValidate onSubmit={submit} className="grid gap-4">
        <FormField
          label="6-digit code"
          description="Type the code, or open the link on this device. Both work once, for 15 minutes."
          error={problem}
        >
          <OtpInput
            id={CODE_ID}
            name="code"
            label="6-digit code"
            value={code}
            autoFocus
            onChange={(value) => {
              setCode(value)
            }}
            onComplete={(value) => {
              // A full code (typed, pasted or suggested by the phone) signs in straight away.
              if (!verify.isPending) check(value)
            }}
          />
        </FormField>
        <Button type="submit" size="lg" className="w-full" busy={verify.isPending}>
          {verify.isPending ? 'Signing in…' : 'Sign in'}
        </Button>
      </form>
      <div className="grid gap-1 text-sm text-muted-foreground">
        <p className="flex flex-wrap items-center gap-x-1">
          Didn't get it?
          <Button
            type="button"
            variant="link"
            className="text-sm"
            busy={resend.isPending}
            onClick={() => {
              resend.mutate()
            }}
          >
            {resend.isPending ? 'Sending…' : 'Send a new email'}
          </Button>
        </p>
        <p className="flex flex-wrap items-center gap-x-1">
          Wrong address?
          <Button type="button" variant="link" className="text-sm" onClick={onChangeEmail}>
            Use a different email
          </Button>
        </p>
      </div>
    </>
  )
}

/** Local development only: the API offers it only when PATHCREATORS_AUTH_DEV_LOGIN_ENABLED. */
function DevLogin({ onDone }: { onDone: (result: SignedIn) => void }) {
  const client = useQueryClient()
  const [email, setEmail] = useState('dev@example.org')
  const login = useMutation({
    mutationFn: () => devSignIn(client, email.trim()),
    onSuccess: onDone,
  })
  return (
    <section
      aria-labelledby="dev-login-title"
      className="grid gap-3 rounded-lg border border-dashed p-card-dense"
    >
      <div className="grid gap-1">
        <h2 id="dev-login-title" className="type-h3 text-foreground">
          Developer sign-in
        </h2>
        <p className="text-sm text-muted-foreground">
          Local development only. Signs you in as anyone, without an email.
        </p>
      </div>
      <form
        noValidate
        className="grid gap-3"
        onSubmit={(event) => {
          event.preventDefault()
          login.mutate()
        }}
      >
        <FormField label="Sign in as" error={login.isError ? errorMessage(login.error) : undefined}>
          <Input
            type="email"
            name="dev-email"
            value={email}
            onChange={(event) => {
              setEmail(event.target.value)
            }}
          />
        </FormField>
        <Button type="submit" variant="outline" className="w-full" busy={login.isPending}>
          Sign in without email
        </Button>
      </form>
    </section>
  )
}
