import type { ComponentProps } from 'react'

import { cn } from '../cn'
import { badgeVariants, type BadgeVariantProps } from './badge-variants'

export type BadgeProps = ComponentProps<'span'> &
  BadgeVariantProps & {
    /** A small dot in the status colour before the text (status pills: "● Ready"). */
    dot?: boolean
  }

/** A label or status pill. Status is always said in words too, never by colour alone. */
export function Badge({
  className,
  variant,
  appearance,
  shape,
  dot = false,
  children,
  ...props
}: BadgeProps) {
  return (
    <span
      data-slot="badge"
      className={cn(badgeVariants({ variant, appearance, shape }), className)}
      {...props}
    >
      {dot && (
        <span
          aria-hidden="true"
          data-slot="badge-dot"
          className="size-1.5 shrink-0 rounded-full bg-current"
        />
      )}
      {children}
    </span>
  )
}
