import type { ComponentProps } from 'react'

import { cn } from '../cn'

/**
 * A placeholder shaped like the content that is loading, so the layout doesn't jump. Decorative:
 * say "Loading…" once for screen readers elsewhere (e.g. `aria-busy` on the region). The pulse
 * stops under reduced motion (theme/index.css).
 */
export function Skeleton({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      data-slot="skeleton"
      aria-hidden="true"
      className={cn('animate-pulse rounded-md bg-muted', className)}
      {...props}
    />
  )
}

/** A few lines of text-shaped skeleton; the last line is shorter. */
export function SkeletonText({ lines = 3, className }: { lines?: number; className?: string }) {
  return (
    <div data-slot="skeleton-text" aria-hidden="true" className={cn('grid gap-2', className)}>
      {Array.from({ length: lines }, (_, i) => (
        <Skeleton
          key={i}
          className={cn('h-4', i === lines - 1 && lines > 1 ? 'w-3/5' : 'w-full')}
        />
      ))}
    </div>
  )
}
