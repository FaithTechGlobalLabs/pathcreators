import { Slot } from 'radix-ui'
import type { ComponentProps } from 'react'

import { cn } from '../cn'
import { buttonVariants, type ButtonVariantProps } from './button-variants'

export type ButtonProps = ComponentProps<'button'> &
  ButtonVariantProps & {
    /** Render the child element (a link, say) with button styles instead of a <button>. */
    asChild?: boolean
  }

export function Button({ className, variant, size, asChild = false, type, ...props }: ButtonProps) {
  const classes = cn(buttonVariants({ variant, size }), className)
  if (asChild) return <Slot.Root data-slot="button" className={classes} {...props} />
  return <button data-slot="button" type={type ?? 'button'} className={classes} {...props} />
}
