import { cn } from '../../../components/cn'
import { Skeleton, SkeletonText } from '../../../components/ui/skeleton'

/**
 * A section loading: a card-shaped placeholder (no "Loading…" text on screen), with the words
 * said once to screen readers.
 */
export function SectionSkeleton({
  label,
  lines = 2,
  tall = false,
  className,
}: {
  /** What is loading, for screen readers: "Loading your app's status…". */
  label: string
  lines?: number
  /** A tall block (an embedded board) instead of lines of text. */
  tall?: boolean
  className?: string
}) {
  return (
    <div aria-busy="true" className={cn('grid gap-3 rounded-lg border bg-card p-5', className)}>
      <span role="status" className="sr-only">
        {label}
      </span>
      <Skeleton className="h-5 w-32" />
      {tall ? (
        <Skeleton className="h-[min(60vh,520px)] w-full" />
      ) : (
        <SkeletonText lines={lines} className="max-w-xl" />
      )}
    </div>
  )
}
