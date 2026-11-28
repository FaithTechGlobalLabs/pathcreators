import type { ComponentProps, ReactNode } from 'react'

import { cn } from '../cn'

export interface EmptyStateProps extends Omit<ComponentProps<'div'>, 'title'> {
  /** A Lucide icon, shown in a muted tile. */
  icon?: ReactNode
  title: ReactNode
  /** Why it is empty and what to do next (voice guide §2). */
  description?: ReactNode
  /** Heading level for the title, to fit the page outline. */
  headingLevel?: 2 | 3 | 4
  /** The next step: usually one Button. */
  action?: ReactNode
}

/** Shown where content will appear later: says why it is empty and offers one next step. */
export function EmptyState({
  icon,
  title,
  description,
  headingLevel = 3,
  action,
  className,
  ...props
}: EmptyStateProps) {
  const Heading = `h${headingLevel}` as const
  return (
    <div
      data-slot="empty-state"
      className={cn(
        'flex flex-col items-center justify-center gap-4 rounded-lg border border-dashed p-8 text-center',
        className,
      )}
      {...props}
    >
      {icon && (
        <div
          aria-hidden="true"
          className="flex size-12 items-center justify-center rounded-lg bg-muted text-foreground [&_svg]:size-6"
        >
          {icon}
        </div>
      )}
      <div className="grid max-w-sm gap-1.5">
        <Heading className="text-lg">{title}</Heading>
        {description && <p className="text-sm text-muted-foreground">{description}</p>}
      </div>
      {action && <div className="flex flex-wrap justify-center gap-2">{action}</div>}
    </div>
  )
}
