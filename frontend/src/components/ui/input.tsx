import type { ComponentProps } from 'react'

import { cn } from '../cn'
import { inputClasses } from './styles'

export function Input({ className, type = 'text', ...props }: ComponentProps<'input'>) {
  return (
    <input
      data-slot="input"
      type={type}
      className={cn(inputClasses, 'h-10', className)}
      {...props}
    />
  )
}
