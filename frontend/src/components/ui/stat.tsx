import { ArrowDownRightIcon, ArrowUpRightIcon, MinusIcon } from 'lucide-react'
import type { ReactNode } from 'react'

import { cn } from '../cn'

export interface StatDelta {
  /** Shown as written: "+12%", "−3", "4 since yesterday". */
  value: ReactNode
  direction: 'up' | 'down' | 'flat'
  /** Whether this change is good news (green), bad news (red) or neither (grey). */
  tone?: 'positive' | 'negative' | 'neutral'
  /** Read after the value by screen readers, e.g. "since yesterday". */
  label?: string
}

const toneClasses = {
  positive: 'text-success-subtle-foreground',
  negative: 'text-destructive-subtle-foreground',
  neutral: 'text-muted-foreground',
} as const

/** A tiny line chart of recent values, drawn in the current colour. Decorative. */
function Sparkline({ values, className }: { values: number[]; className?: string }) {
  if (values.length < 2) return null
  const min = Math.min(...values)
  const max = Math.max(...values)
  const span = max - min || 1
  const points = values
    .map((v, i) => {
      const x = (i / (values.length - 1)) * 100
      const y = 28 - ((v - min) / span) * 24
      return `${x.toFixed(2)},${y.toFixed(2)}`
    })
    .join(' ')
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 100 32"
      preserveAspectRatio="none"
      className={cn('h-8 w-24 overflow-visible', className)}
    >
      <polyline
        points={points}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        vectorEffect="non-scaling-stroke"
        strokeLinejoin="round"
        strokeLinecap="round"
      />
    </svg>
  )
}

/**
 * A KPI: a label, a big number, an optional change and an optional sparkline. Flat card (e0).
 * The change is said in words too ("up 12% since yesterday"), never by colour or arrow alone.
 */
export function Stat({
  label,
  value,
  delta,
  hint,
  trend,
  icon,
  className,
}: {
  label: ReactNode
  value: ReactNode
  delta?: StatDelta
  /** A short line under the number ("of 24 teams"). */
  hint?: ReactNode
  /** Recent values for a sparkline. */
  trend?: number[]
  /** A Lucide icon next to the label. */
  icon?: ReactNode
  className?: string
}) {
  const tone = delta?.tone ?? (delta?.direction === 'flat' ? 'neutral' : 'positive')
  const Arrow =
    delta?.direction === 'up'
      ? ArrowUpRightIcon
      : delta?.direction === 'down'
        ? ArrowDownRightIcon
        : MinusIcon
  const spoken = { up: 'up', down: 'down', flat: 'no change,' } as const
  return (
    <div
      data-slot="stat"
      className={cn(
        'grid gap-2 rounded-lg border bg-card p-card-dense text-card-foreground',
        className,
      )}
    >
      <div className="flex items-center gap-2 text-sm font-medium text-muted-foreground [&_svg]:size-4">
        {icon && <span aria-hidden="true">{icon}</span>}
        {label}
      </div>
      <div className="flex items-end justify-between gap-3">
        <div className="grid gap-1">
          <p className="font-display text-3xl leading-9 font-medium tracking-tight tabular-nums">
            {value}
          </p>
          {(delta ?? hint) && (
            <p className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs">
              {delta && (
                <span
                  data-slot="stat-delta"
                  className={cn('inline-flex items-center gap-0.5 font-medium', toneClasses[tone])}
                >
                  <Arrow aria-hidden="true" className="size-3.5" />
                  <span className="sr-only">{spoken[delta.direction]} </span>
                  {delta.value}
                  {delta.label && <span className="sr-only"> {delta.label}</span>}
                </span>
              )}
              {(hint ?? delta?.label) && (
                <span className="text-muted-foreground" aria-hidden={hint ? undefined : true}>
                  {hint ?? delta?.label}
                </span>
              )}
            </p>
          )}
        </div>
        {trend && (
          <Sparkline
            values={trend}
            className={cn('shrink-0', delta ? toneClasses[tone] : 'text-muted-foreground')}
          />
        )}
      </div>
    </div>
  )
}
