import type { ComponentProps } from 'react'

import { cn } from '../cn'
import { inputClasses } from './styles'

export function Textarea({ className, rows = 3, ...props }: ComponentProps<'textarea'>) {
  return (
    <textarea
      data-slot="textarea"
      rows={rows}
      className={cn(inputClasses, 'min-h-20', className)}
      {...props}
    />
  )
}
