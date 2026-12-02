import type { ReactNode } from 'react'

import { cn } from '../cn'

export interface TimelineItem {
  id: string
  /** What happened: "Rana removed Maya from Lamplight". */
  title: ReactNode
  description?: ReactNode
  /** When: a Date or ISO string for the `<time>` element, and the text to show. */
  time: { dateTime: string; label: ReactNode }
  /** A Lucide icon in the marker; otherwise a dot. */
  icon?: ReactNode
  tone?: 'default' | 'success' | 'warning' | 'info' | 'destructive'
}

const markerTone = {
  default: 'border-border-strong bg-surface-raised text-muted-foreground',
  success: 'border-success-border bg-success-subtle text-success-subtle-foreground',
  warning: 'border-warning-border bg-warning-subtle text-warning-subtle-foreground',
  info: 'border-info-border bg-info-subtle text-info-subtle-foreground',
  destructive: 'border-destructive-border bg-destructive-subtle text-destructive-subtle-foreground',
} as const

/**
 * A vertical list of events in order (the audit log, a team's history). An ordered list: each
 * event has its time as a `<time>` element. Markers are decorative.
 */
export function Timeline({
  items,
  label,
  className,
}: {
  items: TimelineItem[]
  /** The list's accessible name ("Audit log"). */
  label?: string
  className?: string
}) {
  return (
    <ol data-slot="timeline" aria-label={label} className={cn('grid', className)}>
      {items.map((item, i) => (
        <li key={item.id} className="relative grid grid-cols-[1.75rem_1fr] gap-x-3 pb-6 last:pb-0">
          {i < items.length - 1 && (
            <span aria-hidden="true" className="absolute top-8 bottom-1 left-3.5 w-px bg-border" />
          )}
          <span
            aria-hidden="true"
            className={cn(
              'relative mt-0.5 flex size-7 items-center justify-center rounded-full border [&_svg]:size-3.5',
              markerTone[item.tone ?? 'default'],
            )}
          >
            {item.icon ?? <span className="size-1.5 rounded-full bg-current" />}
          </span>
          <div className="grid min-w-0 gap-0.5 pt-1">
            <div className="flex flex-wrap items-baseline justify-between gap-x-3">
              <p className="min-w-0 text-sm font-medium text-foreground">{item.title}</p>
              <time
                dateTime={item.time.dateTime}
                className="text-xs text-muted-foreground tabular-nums"
              >
                {item.time.label}
              </time>
            </div>
            {item.description && (
              <div className="text-sm text-muted-foreground">{item.description}</div>
            )}
          </div>
        </li>
      ))}
    </ol>
  )
}
