import { Progress as ProgressPrimitive } from 'radix-ui'
import type { ComponentProps } from 'react'

import { cn } from '../cn'

const tones = {
  default: 'bg-primary',
  success: 'bg-success',
  info: 'bg-info',
  destructive: 'bg-destructive',
} as const

type ProgressProps = ComponentProps<typeof ProgressPrimitive.Root> & {
  /** Colour of the bar: `success` when complete, `destructive` when over a limit. */
  tone?: keyof typeof tones
  /** `sm` is a 6px bar for tables and cards; `default` the brand's 16px square bar. */
  size?: 'sm' | 'default'
  /** Give the bar a name: either `aria-label` or the id of a visible label. */
  'aria-label'?: string
  'aria-labelledby'?: string
}

/** Brand guide §10 "Progress": a square bar, a deliberate "technical" note. */
export function Progress({
  className,
  value = 0,
  max = 100,
  tone = 'default',
  size = 'default',
  ...props
}: ProgressProps) {
  // Radix treats a value outside 0..max as indeterminate and drops aria-valuenow, so clamp it.
  const clamped = value === null ? null : Math.min(max, Math.max(0, value))
  const percent = max > 0 && clamped !== null ? (clamped / max) * 100 : 0
  return (
    <ProgressPrimitive.Root
      data-slot="progress"
      value={clamped}
      max={max}
      getValueLabel={(v, m) => `${Math.round((v / m) * 100)}%`}
      data-tone={tone}
      className={cn(
        'relative w-full overflow-hidden rounded-none bg-secondary',
        size === 'sm' ? 'h-1.5' : 'h-4',
        className,
      )}
      {...props}
    >
      <ProgressPrimitive.Indicator
        data-slot="progress-indicator"
        className={cn('h-full w-full flex-1 rounded-none transition-transform', tones[tone])}
        style={{ transform: `translateX(-${100 - percent}%)` }}
      />
    </ProgressPrimitive.Root>
  )
}
