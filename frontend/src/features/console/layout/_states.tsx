import { RotateCwIcon } from 'lucide-react'
import type { ReactNode } from 'react'

import { cn } from '../../../components/cn'
import { Alert, AlertDescription, AlertTitle } from '../../../components/ui/alert'
import { Button } from '../../../components/ui/button'
import { Skeleton } from '../../../components/ui/skeleton'

/**
 * Loading, for one view of the console: shapes where the content will be (C-12), and one
 * "Loading …" for screen readers. `variant` picks the shape: rows of a list or table, KPI cards,
 * or a list beside a detail pane.
 */
export function SectionSkeleton({
  label,
  variant = 'rows',
  rows = 5,
  className,
}: {
  /** Read out once: "Loading the teams". */
  label: string
  variant?: 'rows' | 'cards' | 'split' | 'form'
  rows?: number
  className?: string
}) {
  return (
    <div className={cn('grid gap-4', className)} aria-busy="true">
      <p role="status" className="sr-only">
        {label}…
      </p>
      {variant === 'cards' && (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {Array.from({ length: 4 }, (_, i) => (
            <Skeleton key={i} className="h-28 rounded-lg" />
          ))}
        </div>
      )}
      {variant === 'split' ? (
        <div className="grid gap-4 lg:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
          <div className="grid content-start gap-2">
            {Array.from({ length: rows }, (_, i) => (
              <Skeleton key={i} className="h-18 rounded-lg" />
            ))}
          </div>
          <Skeleton className="hidden h-80 rounded-lg lg:block" />
        </div>
      ) : variant === 'form' ? (
        <div className="grid gap-4 md:grid-cols-[minmax(0,18rem)_minmax(0,1fr)]">
          <div className="grid content-start gap-2">
            <Skeleton className="h-5 w-40" />
            <Skeleton className="h-4 w-56" />
          </div>
          <Skeleton className="h-72 rounded-lg" />
        </div>
      ) : (
        <div className="grid gap-2 rounded-lg border p-3">
          <Skeleton className="h-8 w-full max-w-md" />
          {Array.from({ length: rows }, (_, i) => (
            <Skeleton key={i} className="h-11 w-full" />
          ))}
        </div>
      )}
    </div>
  )
}

/** Something didn't load: what happened in plain words, and Try again. */
export function SectionError({
  title = 'This didn’t load',
  children,
  onRetry,
  className,
}: {
  title?: string
  children: ReactNode
  onRetry?: () => void
  className?: string
}) {
  return (
    <Alert variant="destructive" role="alert" icon className={className}>
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription className="grid gap-3">
        <div>{children}</div>
        {onRetry && (
          <div>
            <Button variant="outline" size="sm" onClick={onRetry}>
              <RotateCwIcon aria-hidden="true" />
              Try again
            </Button>
          </div>
        )}
      </AlertDescription>
    </Alert>
  )
}
