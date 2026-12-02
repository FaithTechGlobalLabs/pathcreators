import { ArrowLeftIcon, HouseIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link, useNavigate } from 'react-router'

import { Button } from '../components/ui/button'
import { ErrorState } from '../components/ui/error-state'

/**
 * The "we can't find it" pattern, for any feature: a team, an event or a page that isn't there
 * (or that you can't see). A centred `ErrorState` with a plain reason and a way back: the
 * primary action goes somewhere useful (`backTo`), the secondary goes back a page.
 *
 *   <NotFoundState title="We can't find that team" reason="It may have been withdrawn…"
 *     backTo="/teams" backLabel="Go to your teams" />
 */
export function NotFoundState({
  title = 'Page not found',
  reason = 'The address may be mistyped, or the page may have moved. Check the link, or start again from home.',
  backTo = '/',
  backLabel = 'Go home',
  code = '404',
  headingLevel = 1,
  extra,
}: {
  title?: ReactNode
  reason?: ReactNode
  /** Where the primary button goes. */
  backTo?: string
  backLabel?: string
  code?: ReactNode
  /** `2` when the page already has an h1 (a section that can't find its data). */
  headingLevel?: 1 | 2 | 3
  /** A third action, after the two buttons. */
  extra?: ReactNode
}) {
  const navigate = useNavigate()
  const canGoBack = typeof window !== 'undefined' && window.history.length > 1
  return (
    <ErrorState
      data-testid="not-found"
      code={code}
      title={title}
      reason={reason}
      headingLevel={headingLevel}
      primaryAction={
        <Button asChild>
          <Link to={backTo}>
            {backTo === '/' && <HouseIcon aria-hidden="true" />}
            {backLabel}
          </Link>
        </Button>
      }
      secondaryAction={
        <>
          {canGoBack && (
            <Button
              variant="outline"
              onClick={() => {
                void navigate(-1)
              }}
            >
              <ArrowLeftIcon aria-hidden="true" />
              Go back
            </Button>
          )}
          {extra}
        </>
      }
    />
  )
}

/** The page for an address no route knows. */
export function NotFound() {
  return <NotFoundState />
}
