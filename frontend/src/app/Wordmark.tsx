import { ArrowUpRightIcon } from 'lucide-react'
import { Link } from 'react-router'

import { cn } from '../components/cn'
import { focusRing } from '../components/ui/styles'

/**
 * The PathCreators wordmark: a small yellow tile with FaithTech's ↗ arrow motif (brand guide §3,
 * "arrow tile"; not a logo) and the name in the display face. FaithTech has not approved a
 * lockup, so no FaithTech or Pathfinder logo appears here. When one is approved, swap it in
 * here; nothing else changes.
 */
export function Wordmark({
  collapsed = false,
  className,
}: {
  /** The tile alone (the collapsed sidebar rail); the name stays for screen readers. */
  collapsed?: boolean
  className?: string
}) {
  return (
    <Link
      to="/"
      className={cn(
        'inline-flex min-h-9 items-center gap-2.5 rounded-md font-display text-base font-medium whitespace-nowrap text-foreground',
        focusRing,
        className,
      )}
    >
      <BrandTile />
      <span className={cn(collapsed && 'sr-only')}>PathCreators</span>
    </Link>
  )
}

/** The yellow arrow tile on its own (decorative). */
export function BrandTile({ className }: { className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        'inline-flex size-6 shrink-0 items-center justify-center rounded-md bg-accent text-accent-foreground',
        className,
      )}
    >
      <ArrowUpRightIcon className="size-4" strokeWidth={2.5} />
    </span>
  )
}
