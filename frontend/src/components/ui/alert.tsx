import type { ComponentProps } from 'react'

import { cn } from '../cn'
import { alertVariants, type AlertVariantProps } from './alert-variants'

/**
 * A message box. It is a polite `status` by default; use `role="alert"` only for problems that
 * appear while the person is working and need attention now.
 */
export function Alert({
  className,
  variant,
  role = 'status',
  ...props
}: ComponentProps<'div'> & AlertVariantProps) {
  return (
    <div
      data-slot="alert"
      role={role}
      className={cn(alertVariants({ variant }), className)}
      {...props}
    />
  )
}

export function AlertTitle({ className, ...props }: ComponentProps<'p'>) {
  return (
    <p
      data-slot="alert-title"
      className={cn('col-start-2 leading-5 font-semibold', className)}
      {...props}
    />
  )
}

export function AlertDescription({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      data-slot="alert-description"
      className={cn('col-start-2 grid gap-1 [&_a]:underline [&_a]:underline-offset-4', className)}
      {...props}
    />
  )
}
