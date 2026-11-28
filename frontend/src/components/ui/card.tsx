import type { ComponentProps } from 'react'

import { cn } from '../cn'

/** Brand guide §10 "Card". `feature` is Pathfinder's yellow "Program Progress" card. */
export function Card({
  className,
  variant = 'default',
  ...props
}: ComponentProps<'div'> & { variant?: 'default' | 'feature' }) {
  return (
    <div
      data-slot="card"
      data-variant={variant}
      className={cn(
        'rounded-lg border',
        variant === 'feature'
          ? 'border-transparent bg-accent text-accent-foreground shadow-none'
          : 'bg-card text-card-foreground shadow-sm',
        className,
      )}
      {...props}
    />
  )
}

export function CardHeader({ className, ...props }: ComponentProps<'div'>) {
  return <div data-slot="card-header" className={cn('space-y-1.5 p-6', className)} {...props} />
}

/** A heading: pass the right level for the page with `as` (h2 by default). */
export function CardTitle({
  className,
  as: Heading = 'h2',
  ...props
}: ComponentProps<'h2'> & { as?: 'h2' | 'h3' | 'h4' }) {
  return (
    <Heading
      data-slot="card-title"
      className={cn('font-display text-2xl leading-none font-medium', className)}
      {...props}
    />
  )
}

export function CardDescription({ className, ...props }: ComponentProps<'p'>) {
  return (
    <p
      data-slot="card-description"
      className={cn(
        'text-sm text-muted-foreground in-data-[variant=feature]:text-accent-foreground',
        className,
      )}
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
