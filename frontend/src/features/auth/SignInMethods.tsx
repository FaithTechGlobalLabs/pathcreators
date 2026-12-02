import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useRef, useState, type ReactNode, type SubmitEvent } from 'react'
import { useNavigate } from 'react-router'

import { safeNext } from '../../app/auth/paths'
import { Button } from '../../components/ui/button'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { PasswordInput } from '../../components/ui/password-input'
import {
  Sheet,
  SheetBody,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from '../../components/ui/sheet'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../../components/ui/tabs'
import { useMediaQuery } from '../../components/ui/use-media-query'
import { afterSignIn, errorCode, errorMessage, signInWithPassword } from './api'

export type SignInMethod = 'email' | 'password'

const METHOD_KEY = 'pathcreators-sign-in-method'

/** The email field's id on the email tab, to put focus there from the password tab. */
export const SIGN_IN_EMAIL_ID = 'sign-in-email'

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

/**
 * Two ways to sign in, as segmented tabs (WAI-ARIA tabs from Radix: arrow keys move between them):
 * "Email me a link or code" (the form passed in) and "Password", for people who set one up
 * from an invite link (X-8). The choice is remembered on this browser.
 */
export function SignInMethods({ next, emailForm }: { next: string | null; emailForm: ReactNode }) {
  const [method, setMethod] = useState<SignInMethod>(rememberedMethod)
  const choose = (chosen: SignInMethod) => {
    setMethod(chosen)
    remember(chosen)
  }
  return (
    <Tabs
      variant="segmented"
      value={method}
      onValueChange={(value) => {
        choose(value === 'password' ? 'password' : 'email')
      }}
      className="gap-6"
    >
      <TabsList aria-label="How to sign in" className="grid w-full grid-cols-2">
        <TabsTrigger value="email" className="h-9 max-sm:h-10">
          Email me a link or code
        </TabsTrigger>
        <TabsTrigger value="password" className="h-9 max-sm:h-10">
          Password
        </TabsTrigger>
      </TabsList>
      <TabsContent value="email" className="grid gap-4">
        {emailForm}
      </TabsContent>
      <TabsContent value="password" className="grid gap-4">
        <PasswordSignIn
          next={next}
          onUseEmail={() => {
            choose('email')
          }}
        />
      </TabsContent>
    </Tabs>
  )
}

const PASSWORD_MESSAGES: Record<string, string> = {
  invalid_credentials:
    "That email and password don't match. Check them and try again, or sign in with an email link instead.",
  rate_limited:
    'Too many tries for this address. Wait a few minutes, then try again, or sign in with an email link instead.',
}

/** Email and password (X-8). One message for every wrong combination, as the API gives. */
export function PasswordSignIn({
  next,
  onUseEmail,
}: {
  next: string | null
  /** "Email me a code instead", from the forgot-password sheet. */
  onUseEmail?: () => void
}) {
  const client = useQueryClient()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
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
      <p className="text-sm text-muted-foreground">
        Use the email address and password you chose when you set up your account.
      </p>
      <form noValidate onSubmit={submit} className="grid gap-4">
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
          <PasswordInput
            ref={passwordInput}
            id="sign-in-password"
            name="password"
            autoComplete="current-password"
            value={password}
            onChange={(event) => {
              setPassword(event.target.value)
            }}
          />
        </FormField>
        <Button type="submit" size="lg" className="w-full" busy={signIn.isPending}>
          {signIn.isPending ? 'Signing in…' : 'Sign in'}
        </Button>
      </form>
      <ForgotPassword onUseEmail={onUseEmail} />
    </>
  )
}

/**
 * There is no self-serve reset: organisers send reset links (X-8). Rather than a dead end, a
 * small sheet explains that, and offers the email code, which needs no password at all.
 */
function ForgotPassword({ onUseEmail }: { onUseEmail?: () => void }) {
  const [open, setOpen] = useState(false)
  // Switched to the email tab: focus goes to its email field, not back to the hidden trigger.
  const switched = useRef(false)
  const wide = useMediaQuery('(min-width: 640px)')
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger asChild>
        <Button variant="link" className="justify-self-center text-sm">
          Forgot password?
        </Button>
      </SheetTrigger>
      <SheetContent
        side={wide ? 'right' : 'bottom'}
        onCloseAutoFocus={(event) => {
          if (!switched.current) return
          switched.current = false
          event.preventDefault()
          document.getElementById(SIGN_IN_EMAIL_ID)?.focus()
        }}
      >
        <SheetHeader>
          <SheetTitle>Forgot your password?</SheetTitle>
          <SheetDescription>Your organiser can send you a reset link.</SheetDescription>
        </SheetHeader>
        <SheetBody className="text-[0.9375rem] leading-6">
          <p>
            Ask the person who invited you, or your event&apos;s organiser, for a password reset
            link. Opening it lets you choose a new password, and signs you in.
          </p>
          <p className="text-muted-foreground">
            You don&apos;t have to wait for it: sign in now with a code we email you. No password
            needed.
          </p>
        </SheetBody>
        <SheetFooter>
          <SheetClose asChild>
            <Button variant="outline">Close</Button>
          </SheetClose>
          {onUseEmail && (
            <Button
              onClick={() => {
                switched.current = true
                onUseEmail()
                setOpen(false)
              }}
            >
              Email me a code instead
            </Button>
          )}
        </SheetFooter>
      </SheetContent>
    </Sheet>
  )
}
