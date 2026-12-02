import { ChevronDownIcon } from 'lucide-react'
import type { ComponentProps } from 'react'

import { cn } from '../cn'
import { controlHeight, inputClasses } from './styles'

/**
 * A native `<select>` styled like `Input` (same heights, border, focus and error states), with a
 * chevron. Native keeps the phone pickers and full keyboard support for free. `FormField` wires
 * the label, help and error onto it like any other control.
 */
export function Select({
  className,
  wrapperClassName,
  ...props
}: ComponentProps<'select'> & { wrapperClassName?: string }) {
  return (
    <div data-slot="select-wrapper" className={cn('relative w-full', wrapperClassName)}>
      <select
        data-slot="select"
        className={cn(
          inputClasses,
          controlHeight,
          'cursor-pointer appearance-none pr-9 disabled:cursor-not-allowed',
          className,
        )}
        {...props}
      />
      <ChevronDownIcon
        aria-hidden="true"
        className="pointer-events-none absolute top-1/2 right-3 size-4 -translate-y-1/2 text-muted-foreground"
      />
    </div>
  )
}
