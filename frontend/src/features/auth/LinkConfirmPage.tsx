import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { MailIcon } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router'

import { safeNext, SIGN_IN_PATH } from '../../app/auth/paths'
import { useCurrentUser } from '../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { Skeleton, SkeletonText } from '../../components/ui/skeleton'
import {
  afterSignIn,
  errorCode,
  errorMessage,
  landingAfterSignIn,
  previewLink,
  signInWithLink,
} from './api'
import { AuthHeading, AuthLayout } from './AuthLayout'

/** Read `#token=…` once and take it out of the address bar and the history. */
function takeTokenFromUrl(): string | null {
  const params = new URLSearchParams(window.location.hash.replace(/^#/, ''))
  const token = params.get('token')
  if (window.location.hash) {
    window.history.replaceState(
      window.history.state,
      '',
      window.location.pathname + window.location.search,
    )
  }
  return token && /^[A-Za-z0-9_-]{16,128}$/.test(token) ? token : null
}

/**
 * Where the email link lands. Opening the link signs nobody in: mail scanners open links by
 * themselves. The page first shows which address the link signs in as (masked), so a link
 * someone else sent you can't quietly put you in their account. The person presses
 * "Sign in", which sends the token with a POST. The token is in the URL fragment, so it never
 * reaches a server log or a Referer header.
 */
export function LinkConfirmPage() {
  const [token] = useState(takeTokenFromUrl)
  const client = useQueryClient()
  const navigate = useNavigate()
  const current = useCurrentUser()
  const preview = useQuery({
    queryKey: ['auth', 'link-preview', token],
    queryFn: () => previewLink(client, token ?? ''),
    enabled: token !== null,
    retry: false,
    staleTime: Infinity,
  })
  const confirm = useMutation({
    mutationFn: (value: string) => signInWithLink(client, value),
    onSuccess: (result) => {
      void navigate(landingAfterSignIn(result, safeNext(result.next)), {
        replace: true,
        state: afterSignIn(result),
      })
    },
  })

  const error = preview.error ?? confirm.error
  const failed = token === null || error !== null

  return (
    <AuthLayout>
      <meta name="referrer" content="no-referrer" />
      <AuthHeading title="Sign in to PathCreators" />
      {failed ? (
        <>
          <Alert variant="destructive" role="alert" icon>
            <AlertTitle>
              {token === null
                ? 'This sign-in link is incomplete.'
                : errorCode(error) === 'invalid_link'
                  ? 'This sign-in link has expired or was already used.'
                  : errorMessage(error)}
            </AlertTitle>
            <AlertDescription>
              {token === null
                ? 'Copy the whole link from the email, or ask for a new email.'
                : 'Links work once, for 15 minutes. Ask for a new email to sign in.'}
            </AlertDescription>
          </Alert>
          <Button asChild size="lg" className="w-full">
            <Link to={SIGN_IN_PATH}>Ask for a new sign-in email</Link>
          </Button>
        </>
      ) : !preview.data ? (
        <div aria-busy="true" className="grid gap-4">
          <p role="status" className="sr-only">
            Checking your link…
          </p>
          <SkeletonText lines={2} />
          <Skeleton className="h-11 w-full rounded-lg" />
        </div>
      ) : (
        <>
          <div className="grid gap-3 rounded-lg border bg-subtle p-4">
            <p className="text-sm text-muted-foreground">This link signs you in as</p>
            <p className="flex items-center gap-2 font-medium text-foreground">
              <MailIcon aria-hidden="true" className="size-4 text-muted-foreground" />
              <strong data-testid="link-email" className="font-medium">
                {preview.data.email_hint}
              </strong>
            </p>
          </div>
          {current && (
            <Alert variant="info" icon>
              <AlertDescription>
                You're signed in as <strong>{current.display_name}</strong> now. Signing in switches
                this browser to the account above.
              </AlertDescription>
            </Alert>
          )}
          <Button
            size="lg"
            className="w-full"
            busy={confirm.isPending}
            onClick={() => {
              confirm.mutate(token)
            }}
          >
            {confirm.isPending ? 'Signing in…' : 'Sign in'}
          </Button>
          <p className="text-sm text-muted-foreground">
            Not your address? Close this page. Nothing happens until you press the button.
          </p>
        </>
      )}
    </AuthLayout>
  )
}
