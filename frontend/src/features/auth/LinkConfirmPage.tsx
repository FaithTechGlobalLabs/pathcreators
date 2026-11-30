import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router'

import { safeNext, SIGN_IN_PATH } from '../../app/auth/paths'
import { useCurrentUser } from '../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import {
  afterSignIn,
  errorCode,
  errorMessage,
  landingAfterSignIn,
  previewLink,
  signInWithLink,
} from './api'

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
    <section className="mx-auto max-w-md space-y-6">
      <meta name="referrer" content="no-referrer" />
      <h1 className="text-2xl">Sign in to PathCreators</h1>
      {failed ? (
        <Alert variant="destructive" role="alert">
          <AlertTitle>
            {token === null
              ? 'This sign-in link is incomplete.'
              : errorCode(error) === 'invalid_link'
                ? 'This sign-in link has expired or was already used.'
                : errorMessage(error)}
          </AlertTitle>
          <AlertDescription>
            <p>
              {token === null
                ? 'Copy the whole link from the email, or ask for a new email.'
                : 'Links work once, for 15 minutes. Ask for a new email to sign in.'}
            </p>
            <p>
              <Link to={SIGN_IN_PATH}>Ask for a new sign-in email</Link>
            </p>
          </AlertDescription>
        </Alert>
      ) : !preview.data ? (
        <p role="status" className="text-muted-foreground">
          Checking your link…
        </p>
      ) : (
        <>
          <div className="space-y-2">
            <p>
              This link signs you in as{' '}
              <strong data-testid="link-email">{preview.data.email_hint}</strong>.
            </p>
            {current && (
              <p>
                You're signed in as <strong>{current.display_name}</strong> now. Signing in switches
                this browser to the account above.
              </p>
            )}
            <p className="text-muted-foreground">
              Not your address? Close this page. Nothing happens until you press the button.
            </p>
          </div>
          <Button
            size="lg"
            disabled={confirm.isPending}
            onClick={() => {
              confirm.mutate(token)
            }}
          >
            {confirm.isPending ? 'Signing in…' : 'Sign in'}
          </Button>
        </>
      )}
    </section>
  )
}
