import type { ReactNode } from 'react'

import { cn } from '../cn'

export type Status = 'idle' | 'pending' | 'running' | 'success' | 'failed' | 'warning'

const dotClasses: Record<Status, string> = {
  idle: 'bg-muted-foreground',
  pending: 'bg-muted-foreground',
  running: 'bg-info',
  success: 'bg-success',
  failed: 'bg-destructive',
  warning: 'bg-warning',
}

const pillClasses: Record<Status, string> = {
  idle: 'border-border bg-subtle text-muted-foreground',
  pending: 'border-border bg-subtle text-muted-foreground',
  running: 'border-info-border bg-info-subtle text-info-subtle-foreground',
  success: 'border-success-border bg-success-subtle text-success-subtle-foreground',
  failed: 'border-destructive-border bg-destructive-subtle text-destructive-subtle-foreground',
  warning: 'border-warning-border bg-warning-subtle text-warning-subtle-foreground',
}

/**
 * A small coloured dot for a status. Decorative: always put the status in words next to it (or
 * use `LiveStatus`). `pulse` adds a soft ring for something in progress; it doesn't move under
 * reduced motion.
 */
export function StatusDot({
  status,
  pulse = status === 'running',
  className,
}: {
  status: Status
  pulse?: boolean
  className?: string
}) {
  return (
    <span
      data-slot="status-dot"
      data-status={status}
      aria-hidden="true"
      className={cn('relative inline-flex size-2 shrink-0', className)}
    >
      {pulse && (
        <span
          className={cn(
            'absolute inset-0 rounded-full opacity-60 motion-safe:animate-ping',
            dotClasses[status],
          )}
        />
      )}
      <span className={cn('relative inline-flex size-2 rounded-full', dotClasses[status])} />
    </span>
  )
}

/**
 * A status pill: dot plus words ("Running", "Failed"). With `live`, changes are announced
 * politely (role=status), for a value that updates on its own (a build, a repository setup).
 */
export function LiveStatus({
  status,
  children,
  live = false,
  pulse,
  className,
}: {
  status: Status
  /** The status in words. */
  children: ReactNode
  live?: boolean
  pulse?: boolean
  className?: string
}) {
  return (
    <span
      data-slot="live-status"
      data-status={status}
      {...(live ? { role: 'status' } : {})}
      className={cn(
        'inline-flex w-fit items-center gap-1.5 rounded-full border px-2 py-0.5 text-xs leading-4 font-medium whitespace-nowrap',
        pillClasses[status],
        className,
      )}
    >
      <StatusDot status={status} pulse={pulse} />
      {children}
    </span>
  )
}
