import type { ReactNode } from 'react'
import { Link, Navigate, useLocation } from 'react-router'

import { cn } from '../../components/cn'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { focusRing } from '../../components/ui/styles'
import { signInPath } from './paths'
import { hasAnyRole } from './roles'
import { useSession } from './session'

/**
 * Route guard: shows `children` only to signed-in people (with one of `roles`, if given).
 * Signed-out people go to the sign-in page and come back here afterwards. The API enforces the
 * same rules; this keeps people from landing on pages that would only show errors.
 */
export function RequireAuth({
  roles,
  children,
}: {
  roles?: readonly string[]
  children: ReactNode
}) {
  const session = useSession()
  const location = useLocation()

  if (session.isPending) {
    return (
      <p role="status" className="text-muted-foreground">
        Checking that you're signed in…
      </p>
    )
  }
  if (session.isError) {
    return (
      <Alert variant="destructive" role="alert">
        <AlertTitle>We couldn't check that you're signed in.</AlertTitle>
        <AlertDescription>
          <p>PathCreators didn't answer. Check your internet connection, then try again.</p>
          <div>
            <Button variant="outline" size="sm" onClick={() => void session.refetch()}>
              Try again
            </Button>
          </div>
        </AlertDescription>
      </Alert>
    )
  }
  if (!session.data.authenticated) {
    return <Navigate to={signInPath(location.pathname + location.search)} replace />
  }
  if (!hasAnyRole(session.data.user, roles)) return <NoAccess />
  return children
}

export function NoAccess() {
  return (
    <section className="space-y-2">
      <h1 className="text-2xl">You can't open this page</h1>
      <p>Your account doesn't have access to it. If you think it should, ask a FaithTech admin.</p>
      <p>
        <Link to="/" className={cn('rounded-sm text-link underline underline-offset-4', focusRing)}>
          Go back to the start
        </Link>
      </p>
    </section>
  )
}
