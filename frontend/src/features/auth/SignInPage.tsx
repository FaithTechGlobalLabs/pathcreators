import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState, type SubmitEvent } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router'

import { safeNext } from '../../app/auth/paths'
import { useSession } from '../../app/auth/session'
import { cn } from '../../components/cn'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/card'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { focusRing } from '../../components/ui/styles'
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
import { SignInMethods } from './SignInMethods'

const linkClass = cn('rounded-sm text-link underline underline-offset-4', focusRing)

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
      <section className="mx-auto max-w-md space-y-4">
        <h1 className="text-2xl">You're signed in</h1>
        <p>
          You're signed in as <strong>{session.data.user.display_name}</strong> (
          {session.data.user.email}).
        </p>
        <Button asChild>
          <Link to={next ?? '/'}>Continue</Link>
        </Button>
      </section>
    )
  }

  return (
    <section className="mx-auto max-w-md space-y-6">
      {signedOut && !sentTo && (
        <Alert variant="success">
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
      <footer className="border-t pt-4 text-sm text-muted-foreground">
        <Link
          to="/how-this-was-built"
          className={cn('rounded-sm underline underline-offset-4 hover:text-foreground', focusRing)}
        >
          How PathCreators was built
        </Link>
      </footer>
    </section>
  )
}

function EmailStep({ next, onSent }: { next: string | null; onSent: (email: string) => void }) {
  const client = useQueryClient()
  const [email, setEmail] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const input = useRef<HTMLInputElement>(null)
  const start = useMutation({
    mutationFn: (address: string) => startSignIn(client, address, next),
    onSuccess: (_result, address) => {
      onSent(address)
    },
    onError: (error) => {
      setProblem(errorMessage(error))
      input.current?.focus()
    },
  })

  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault()
    const address = email.trim()
    if (!address.includes('@')) {
      setProblem('Enter your email address, like maya@example.org.')
      input.current?.focus()
      return
    }
    setProblem(null)
    start.mutate(address)
  }

  const emailForm = (
    <>
      <p className="text-muted-foreground">
        Enter your email address. We'll email you a code and a link to sign in.
      </p>
      <form noValidate onSubmit={submit} className="space-y-4">
        <FormField label="Email address" error={problem}>
          <Input
            ref={input}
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
        <Button type="submit" busy={start.isPending}>
          {start.isPending ? 'Sending…' : 'Email me a code'}
        </Button>
      </form>
    </>
  )
  return (
    <>
      <h1 className="text-2xl">Sign in to PathCreators</h1>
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
  const input = useRef<HTMLInputElement>(null)

  useEffect(() => {
    input.current?.focus()
  }, [])

  const verify = useMutation({
    mutationFn: (value: string) => signInWithCode(client, email, value),
    onSuccess: onDone,
    onError: (error) => {
      setProblem(errorMessage(error))
      if (errorCode(error) !== 'too_many_attempts') input.current?.focus()
    },
  })
  const resend = useMutation({
    mutationFn: () => startSignIn(client, email, next),
    onSuccess: () => {
      setResent(true)
      setProblem(null)
      setCode('')
      input.current?.focus()
    },
    onError: (error) => {
      setProblem(errorMessage(error))
    },
  })

  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault()
    const value = cleanCode(code)
    if (!CODE_PATTERN.test(value)) {
      setProblem('Enter the 6 digits from the email.')
      input.current?.focus()
      return
    }
    setProblem(null)
    setResent(false)
    verify.mutate(value)
  }

  return (
    <>
      <div className="space-y-2">
        <h1 className="text-2xl">Check your email</h1>
        <p>
          We sent a code and a link to <strong>{email}</strong>. It can take a minute to arrive.
          Type the code here, or open the link on this device.
        </p>
      </div>
      {resent && (
        <Alert variant="info">
          <AlertTitle>We sent a new email.</AlertTitle>
          <AlertDescription>Use the code from the newest one.</AlertDescription>
        </Alert>
      )}
      <form noValidate onSubmit={submit} className="space-y-4">
        <FormField
          label="6-digit code"
          description="The code and the link work once, for 15 minutes."
          error={problem}
        >
          <Input
            ref={input}
            name="code"
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={9}
            className="max-w-48 font-mono text-lg tracking-widest"
            value={code}
            onChange={(event) => {
              setCode(event.target.value)
            }}
          />
        </FormField>
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" busy={verify.isPending}>
            {verify.isPending ? 'Signing in…' : 'Sign in'}
          </Button>
          <Button
            type="button"
            variant="outline"
            busy={resend.isPending}
            onClick={() => {
              resend.mutate()
            }}
          >
            {resend.isPending ? 'Sending…' : 'Send a new email'}
          </Button>
        </div>
      </form>
      <p className="text-sm text-muted-foreground">
        Wrong address?{' '}
        <button type="button" className={cn(linkClass, 'cursor-pointer')} onClick={onChangeEmail}>
          Use a different email
        </button>
      </p>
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
    <Card>
      <CardHeader>
        <CardTitle className="text-lg">Developer sign-in</CardTitle>
        <CardDescription>
          Local development only. Signs you in as anyone, without an email.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form
          noValidate
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault()
            login.mutate()
          }}
        >
          <FormField
            label="Sign in as"
            error={login.isError ? errorMessage(login.error) : undefined}
          >
            <Input
              type="email"
              name="dev-email"
              value={email}
              onChange={(event) => {
                setEmail(event.target.value)
              }}
            />
          </FormField>
          <Button type="submit" variant="outline" busy={login.isPending}>
            Sign in without email
          </Button>
        </form>
      </CardContent>
    </Card>
  )
}
