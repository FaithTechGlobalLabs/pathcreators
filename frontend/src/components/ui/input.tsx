import type { ComponentProps } from 'react'

import { cn } from '../cn'
import { controlHeight, inputClasses } from './styles'

/** A text field: 44px on phones, 40px from `md` up. Use it inside a `FormField`. */
export function Input({ className, type = 'text', ...props }: ComponentProps<'input'>) {
  return (
    <input
      data-slot="input"
      type={type}
      className={cn(inputClasses, controlHeight, className)}
      {...props}
    />
  )
}
