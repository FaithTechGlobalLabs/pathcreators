import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Tabs } from 'radix-ui'
import { useRef, useState, type ReactNode, type SubmitEvent } from 'react'
import { useNavigate } from 'react-router'

import { safeNext } from '../../app/auth/paths'
import { cn } from '../../components/cn'
import { Button } from '../../components/ui/button'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { focusRing } from '../../components/ui/styles'
import { ShowPassword } from '../invites/ShowPassword'
import { afterSignIn, errorCode, errorMessage, signInWithPassword } from './api'

export type SignInMethod = 'email' | 'password'

const METHOD_KEY = 'pathcreators-sign-in-method'

/** The tab chosen last time on this browser (a convenience; email if unknown). */
function rememberedMethod(): SignInMethod {
  try {
    return localStorage.getItem(METHOD_KEY) === 'password' ? 'password' : 'email'
  } catch {
    return 'email'
  }
}

function remember(method: SignInMethod) {
  try {
    localStorage.setItem(METHOD_KEY, method)
  } catch {
    // Storage blocked: the page still works, it just starts on the email tab.
  }
}

const tabClass = cn(
  'inline-flex min-h-10 flex-1 cursor-pointer items-center justify-center rounded-md px-3 py-2 text-sm font-medium',
  'text-muted-foreground hover:text-foreground',
  'data-[state=active]:bg-background data-[state=active]:text-foreground data-[state=active]:shadow-sm',
  focusRing,
)

/**
 * Two ways to sign in, as tabs (WAI-ARIA tabs from Radix: arrow keys move between them):
 * "Email me a link or code" (the form passed in) and "Password", for people who set one up
 * from an invite link (X-8).
 */
export function SignInMethods({ next, emailForm }: { next: string | null; emailForm: ReactNode }) {
  const [method, setMethod] = useState<SignInMethod>(rememberedMethod)
  return (
    <Tabs.Root
      value={method}
      onValueChange={(value) => {
        const chosen: SignInMethod = value === 'password' ? 'password' : 'email'
        setMethod(chosen)
        remember(chosen)
      }}
      className="space-y-6"
    >
      <Tabs.List aria-label="How to sign in" className="flex gap-1 rounded-lg bg-muted p-1">
        <Tabs.Trigger value="email" className={tabClass}>
          Email me a link or code
        </Tabs.Trigger>
        <Tabs.Trigger value="password" className={tabClass}>
          Password
        </Tabs.Trigger>
      </Tabs.List>
      <Tabs.Content value="email" className={cn('space-y-4 rounded-sm', focusRing)}>
        {emailForm}
      </Tabs.Content>
      <Tabs.Content value="password" className={cn('space-y-4 rounded-sm', focusRing)}>
        <PasswordSignIn next={next} />
      </Tabs.Content>
    </Tabs.Root>
  )
}

const PASSWORD_MESSAGES: Record<string, string> = {
  invalid_credentials:
    "That email and password don't match. Check them and try again, or sign in with an email link instead.",
  rate_limited:
    'Too many tries for this address. Wait a few minutes, then try again, or sign in with an email link instead.',
}

/** Email and password (X-8). One message for every wrong combination, as the API gives. */
export function PasswordSignIn({ next }: { next: string | null }) {
  const client = useQueryClient()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [shown, setShown] = useState(false)
  const [problems, setProblems] = useState<{ email?: string; password?: string }>({})
  const emailInput = useRef<HTMLInputElement>(null)
  const passwordInput = useRef<HTMLInputElement>(null)

  const signIn = useMutation({
    mutationFn: () => signInWithPassword(client, email.trim(), password, next),
    onSuccess: (result) => {
      void navigate(safeNext(next ?? result.next) ?? '/', {
        replace: true,
        state: afterSignIn(result),
      })
    },
    onError: (error) => {
      const code = errorCode(error)
      if (code === 'invalid_email') {
        setProblems({ email: errorMessage(error) })
        emailInput.current?.focus()
        return
      }
      setProblems({ password: (code && PASSWORD_MESSAGES[code]) ?? errorMessage(error) })
      if (document.activeElement !== passwordInput.current) passwordInput.current?.focus()
    },
  })

  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault()
    const found: { email?: string; password?: string } = {}
    if (!email.trim().includes('@'))
      found.email = 'Enter your email address, like maya@example.org.'
    if (!password) found.password = 'Enter your password.'
    setProblems(found)
    if (found.email) {
      if (document.activeElement !== emailInput.current) emailInput.current?.focus()
      return
    }
    if (found.password) {
      if (document.activeElement !== passwordInput.current) passwordInput.current?.focus()
      return
    }
    signIn.mutate()
  }

  return (
    <>
      <p className="text-muted-foreground">
        Use the email address and password you chose when you set up your account.
      </p>
      <form noValidate onSubmit={submit} className="space-y-4">
        <FormField label="Email address" error={problems.email}>
          <Input
            ref={emailInput}
            type="email"
            name="email"
            autoComplete="username"
            inputMode="email"
            value={email}
            onChange={(event) => {
              setEmail(event.target.value)
            }}
          />
        </FormField>
        <FormField label="Password" error={problems.password}>
          <Input
            ref={passwordInput}
            id="sign-in-password"
            type={shown ? 'text' : 'password'}
            name="password"
            autoComplete="current-password"
            autoCapitalize="none"
            spellCheck={false}
            value={password}
            onChange={(event) => {
              setPassword(event.target.value)
            }}
          />
        </FormField>
        <ShowPassword shown={shown} onChange={setShown} controls="sign-in-password" />
        <Button type="submit" busy={signIn.isPending}>
          {signIn.isPending ? 'Signing in…' : 'Sign in'}
        </Button>
      </form>
      <p className="text-sm text-muted-foreground">
        Forgot your password? Ask your organiser for a reset link.
      </p>
    </>
  )
}
