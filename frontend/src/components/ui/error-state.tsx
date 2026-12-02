import type { ComponentProps, ReactNode } from 'react'

import { cn } from '../cn'

/**
 * A whole-page or whole-panel problem: not found, no access, something broke. No illustration:
 * an optional code ("404"), a title that says what happened, the reason and what to do, and up to
 * two actions (primary first). The title is an h1 by default, for an error page.
 */
export function ErrorState({
  code,
  title,
  reason,
  primaryAction,
  secondaryAction,
  headingLevel = 1,
  className,
  ...props
}: Omit<ComponentProps<'section'>, 'title'> & {
  /** A short code above the title: "404", "Error 500". */
  code?: ReactNode
  title: ReactNode
  /** What happened and what to do next, in plain words (voice guide §1.4). */
  reason?: ReactNode
  primaryAction?: ReactNode
  secondaryAction?: ReactNode
  headingLevel?: 1 | 2 | 3 | 4
}) {
  const Heading = `h${String(headingLevel)}` as 'h1' | 'h2' | 'h3' | 'h4'
  return (
    <section
      data-slot="error-state"
      className={cn(
        'mx-auto grid max-w-narrow justify-items-start gap-4 py-16 sm:py-24',
        className,
      )}
      {...props}
    >
      {code && <p className="font-mono text-sm font-medium text-muted-foreground">{code}</p>}
      <Heading className="type-h1 text-foreground">{title}</Heading>
      {reason && <div className="text-[0.9375rem] leading-6 text-muted-foreground">{reason}</div>}
      {(primaryAction ?? secondaryAction) && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          {primaryAction}
          {secondaryAction}
        </div>
      )}
    </section>
  )
}
