import type { ReactNode } from 'react'
import { Link, Navigate, useLocation } from 'react-router'

import { Button } from '../../components/ui/button'
import { ErrorState } from '../../components/ui/error-state'
import { Skeleton } from '../../components/ui/skeleton'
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
      <div aria-busy="true" className="grid gap-4">
        <p role="status" className="sr-only">
          Checking that you're signed in…
        </p>
        <Skeleton className="h-9 w-64" />
        <Skeleton className="h-5 w-96 max-w-full" />
        <Skeleton className="mt-4 h-40" />
      </div>
    )
  }
  if (session.isError) {
    return (
      <ErrorState
        role="alert"
        title="We couldn't check that you're signed in."
        reason="PathCreators didn't answer. Check your internet connection, then try again."
        primaryAction={
          <Button busy={session.isFetching} onClick={() => void session.refetch()}>
            Try again
          </Button>
        }
      />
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
    <ErrorState
      code="No access"
      title="You can't open this page"
      reason="Your account doesn't have access to it. If you think it should, ask a FaithTech admin."
      primaryAction={
        <Button asChild>
          <Link to="/">Go home</Link>
        </Button>
      }
    />
  )
}
