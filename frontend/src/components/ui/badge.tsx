import type { ComponentProps } from 'react'

import { cn } from '../cn'
import { badgeVariants, type BadgeVariantProps } from './badge-variants'

export function Badge({
  className,
  variant,
  ...props
}: ComponentProps<'span'> & BadgeVariantProps) {
  return <span data-slot="badge" className={cn(badgeVariants({ variant }), className)} {...props} />
}
