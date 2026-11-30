import type { CSSProperties } from 'react'

import { cn } from '../../components/cn'
import { scrub } from './scenes'

/**
 * A square bar on a track, to scale (`value` / `max`). Decorative: the number it shows is
 * always written next to it, so screen readers skip it. A tiny value still shows a sliver.
 *
 * Inside a scene it can move with the scroll over its slice (`from` to `to`) of the scene's
 * progress: `grow` draws it from the left, `pop` makes a sliver appear.
 */
export function Bar({
  value,
  max,
  className,
  size = 'h-6',
  motion,
}: {
  value: number
  max: number
  className: string
  size?: string
  motion?: { from: number; to: number; effect?: 'grow' | 'pop' }
}) {
  const share = max > 0 ? Math.min(1, value / max) : 0
  const style: CSSProperties = {
    width: `max(3px, ${(share * 100).toFixed(3)}%)`,
    ...(motion && scrub(motion.from, motion.to)),
  }
  return (
    <div aria-hidden="true" className={cn('w-full', size)}>
      <div
        className={cn(
          'build-story-bar h-full',
          motion && 'bs-scrub',
          motion && (motion.effect === 'pop' ? 'bs-a-pop' : 'bs-a-grow'),
          className,
        )}
        style={style}
      />
    </div>
  )
}
