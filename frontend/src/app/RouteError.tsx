import { HouseIcon, RotateCwIcon } from 'lucide-react'
import { useEffect } from 'react'
import { isRouteErrorResponse, Link, useRouteError } from 'react-router'

import { Button } from '../components/ui/button'
import { ErrorState } from '../components/ui/error-state'
import { NotFoundState } from './NotFound'
import { reportCaughtError } from './report-error'

/**
 * The router's `errorElement`: when a page crashes, a calm page with a way forward (try again,
 * go home) instead of React Router's developer screen. An unknown address that a loader
 * reports as 404 gets the not-found page. The error is still reported.
 */
export function RouteError() {
  const error = useRouteError()
  const notFound = isRouteErrorResponse(error) && error.status === 404

  useEffect(() => {
    if (!notFound) reportCaughtError(error)
  }, [error, notFound])

  if (notFound) return <NotFoundState />
  return (
    <ErrorState
      data-testid="route-error"
      code="Something went wrong"
      title="This page stopped working"
      reason="Something on this page broke while it was loading. Try again; if it keeps happening, go home and come back to it, or tell your event’s organiser."
      primaryAction={
        <Button
          onClick={() => {
            window.location.reload()
          }}
        >
          <RotateCwIcon aria-hidden="true" />
          Try again
        </Button>
      }
      secondaryAction={
        <Button asChild variant="outline">
          {/* A full load, so whatever broke starts fresh. */}
          <Link to="/" reloadDocument>
            <HouseIcon aria-hidden="true" />
            Go home
          </Link>
        </Button>
      }
    />
  )
}

/** When the shell itself fails: the same message on a bare page, with its own landmarks. */
export function RootError() {
  return (
    <main
      id="main-content"
      tabIndex={-1}
      className="min-h-dvh bg-background px-4 text-foreground outline-none"
    >
      <RouteError />
    </main>
  )
}
