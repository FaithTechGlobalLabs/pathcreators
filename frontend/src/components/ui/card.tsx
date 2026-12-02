import type { ComponentProps } from 'react'

import { cn } from '../cn'

type CardElevation = 'flat' | 'raised'

/**
 * Brand guide §7 and §10 "Card". Flat (e0) by default: the `card` surface and a 1px border, no
 * shadow. `elevation="raised"` is e1 (raised surface, stronger border, shadow) for something that
 * floats. `interactive` adds a hover border for cards that are one big link. `feature` is
 * Pathfinder's yellow "Program Progress" card.
 */
export function Card({
  className,
  variant = 'default',
  elevation = 'flat',
  interactive = false,
  ...props
}: ComponentProps<'div'> & {
  variant?: 'default' | 'feature'
  elevation?: CardElevation
  interactive?: boolean
}) {
  return (
    <div
      data-slot="card"
      data-variant={variant}
      data-elevation={elevation}
      className={cn(
        'rounded-lg border',
        variant === 'feature'
          ? 'border-transparent bg-accent text-accent-foreground shadow-none'
          : elevation === 'raised'
            ? 'border-border-strong bg-surface-raised text-card-foreground shadow-e1'
            : 'bg-card text-card-foreground',
        interactive && 'transition-colors hover:border-border-strong',
        className,
      )}
      {...props}
    />
  )
}

/** The header; put a `CardAction` in it for a button or menu on the right. */
export function CardHeader({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      data-slot="card-header"
      className={cn(
        'grid auto-rows-min items-start gap-x-4 gap-y-1.5 p-6 has-data-[slot=card-action]:grid-cols-[1fr_auto]',
        className,
      )}
      {...props}
    />
  )
}

/** A heading: pass the right level for the page with `as` (h2 by default). `size="sm"` is the
 * compact UI title (16px Inter semibold, `type-h3`) for dense cards. */
export function CardTitle({
  className,
  as: Heading = 'h2',
  size = 'default',
  ...props
}: ComponentProps<'h2'> & { as?: 'h2' | 'h3' | 'h4'; size?: 'default' | 'sm' }) {
  return (
    <Heading
      data-slot="card-title"
      className={cn(
        'col-start-1',
        size === 'sm' ? 'type-h3' : 'font-display text-2xl leading-none font-medium',
        className,
      )}
      {...props}
    />
  )
}

export function CardDescription({ className, ...props }: ComponentProps<'p'>) {
  return (
    <p
      data-slot="card-description"
      className={cn(
        'col-start-1 text-sm text-muted-foreground in-data-[variant=feature]:text-accent-foreground',
        className,
      )}
      {...props}
    />
  )
}

/** Top-right of a `CardHeader`: one button, a link or a `DropdownMenu`. */
export function CardAction({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      data-slot="card-action"
      className={cn('col-start-2 row-span-2 row-start-1 self-start justify-self-end', className)}
      {...props}
    />
  )
}

export function CardContent({ className, ...props }: ComponentProps<'div'>) {
  return <div data-slot="card-content" className={cn('p-6 pt-0', className)} {...props} />
}

export function CardFooter({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      data-slot="card-footer"
      className={cn('flex items-center p-6 pt-0', className)}
      {...props}
    />
  )
}
