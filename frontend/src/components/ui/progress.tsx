import { Progress as ProgressPrimitive } from 'radix-ui'
import type { ComponentProps } from 'react'

import { cn } from '../cn'

type ProgressProps = ComponentProps<typeof ProgressPrimitive.Root> & {
  /** Give the bar a name: either `aria-label` or the id of a visible label. */
  'aria-label'?: string
  'aria-labelledby'?: string
}

/** Brand guide §10 "Progress": a square bar, a deliberate "technical" note. */
export function Progress({ className, value = 0, max = 100, ...props }: ProgressProps) {
  // Radix treats a value outside 0..max as indeterminate and drops aria-valuenow, so clamp it.
  const clamped = value === null ? null : Math.min(max, Math.max(0, value))
  const percent = max > 0 && clamped !== null ? (clamped / max) * 100 : 0
  return (
    <ProgressPrimitive.Root
      data-slot="progress"
      value={clamped}
      max={max}
      getValueLabel={(v, m) => `${Math.round((v / m) * 100)}%`}
      className={cn('relative h-4 w-full overflow-hidden rounded-none bg-secondary', className)}
      {...props}
    >
      <ProgressPrimitive.Indicator
        data-slot="progress-indicator"
        className="h-full w-full flex-1 rounded-none bg-primary transition-transform"
        style={{ transform: `translateX(-${100 - percent}%)` }}
      />
    </ProgressPrimitive.Root>
  )
}
