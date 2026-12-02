import type { ComponentProps, ReactNode } from 'react'

import { cn } from '../cn'

/**
 * A page wrapper for one task at a time (sign-in, the intake, approving a device, joining a
 * team): a narrow centred column, an optional back link above the title, and nothing else
 * competing for attention. `width="content"` for wider tasks. It is content, not chrome: render
 * it inside the shell's <main> (or an auth layout without the nav).
 */
export function FocusedLayout({
  title,
  description,
  back,
  eyebrow,
  width = 'narrow',
  titleAs: Title = 'h1',
  children,
  footer,
  className,
  ...props
}: Omit<ComponentProps<'div'>, 'title'> & {
  /** The task's h1. Leave it out if the children bring their own. */
  title?: ReactNode
  description?: ReactNode
  /** A link back to where the task started ("‹ Lamplight"). */
  back?: ReactNode
  /** A short context line above the title ("Beirut Build Night"). */
  eyebrow?: ReactNode
  width?: 'narrow' | 'content'
  /** The title's element (`h1` on a page). */
  titleAs?: 'h1' | 'h2' | 'h3' | 'h4'
  /** Small print under the content ("Having trouble? …"). */
  footer?: ReactNode
}) {
  return (
    <div
      data-slot="focused-layout"
      className={cn(
        'mx-auto grid w-full gap-card py-6 sm:py-12',
        width === 'narrow' ? 'max-w-narrow' : 'max-w-content',
        className,
      )}
      {...props}
    >
      {(back ?? eyebrow ?? title ?? description) && (
        <div className="grid gap-2">
          {back && <div className="mb-2 text-sm">{back}</div>}
          {eyebrow && <p className="text-sm font-medium text-muted-foreground">{eyebrow}</p>}
          {title && <Title className="type-h1 text-foreground">{title}</Title>}
          {description && (
            <div className="text-[0.9375rem] leading-6 text-muted-foreground">{description}</div>
          )}
        </div>
      )}
      {children}
      {footer && <div className="text-sm text-muted-foreground">{footer}</div>}
    </div>
  )
}
