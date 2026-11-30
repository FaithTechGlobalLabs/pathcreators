import type { CSSProperties } from 'react'

import { cn } from '../../components/cn'

/**
 * A square bar on a track, to scale (`value` / `max`). Decorative: the number it shows is
 * always written next to it, so screen readers skip it. A tiny value still shows a sliver.
 */
export function Bar({
  value,
  max,
  className,
  delay = 0,
  size = 'h-6',
}: {
  value: number
  max: number
  className: string
  delay?: number
  size?: string
}) {
  const share = max > 0 ? Math.min(1, value / max) : 0
  const style: CSSProperties = {
    width: `max(3px, ${(share * 100).toFixed(3)}%)`,
    animationDelay: `${delay}ms`,
  }
  return (
    <div aria-hidden="true" className={cn('w-full', size)}>
      <div className={cn('build-story-bar h-full', className)} style={style} />
    </div>
  )
}
