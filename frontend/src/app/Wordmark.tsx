import { Link } from 'react-router'

import { focusRing } from '../components/ui/styles'
import { cn } from '../components/cn'

/**
 * The PathCreators wordmark: plain text in the display face (brand guide §3). FaithTech has not
 * approved a lockup, so no FaithTech or Pathfinder logo appears here. When one is approved,
 * swap it in here; nothing else changes.
 */
export function Wordmark() {
  return (
    <Link
      to="/"
      className={cn(
        'font-display text-xl font-medium whitespace-nowrap text-foreground rounded-sm',
        focusRing,
      )}
    >
      PathCreators
    </Link>
  )
}
