import { useState, type ComponentProps, type ReactNode } from 'react'

import { cn } from '../../components/cn'
import { controlHeight, inputClasses } from '../../components/ui/styles'

const grouped = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 })

/**
 * A whole-number field that reads like money or a count: grouped digits ("2,000,000") with a
 * unit before ("$") or after ("tokens"). While you type it shows the plain digits, so the caret
 * never jumps; anything that isn't a digit is ignored. Empty is `NaN`, for the form's "enter a
 * number" check. (Local: components/ui has no number-with-unit input yet.)
 */
export function AmountInput({
  value,
  onValueChange,
  prefix,
  suffix,
  className,
  onFocus,
  onBlur,
  ...props
}: Omit<ComponentProps<'input'>, 'value' | 'onChange' | 'type' | 'prefix'> & {
  value: number
  onValueChange: (value: number) => void
  prefix?: ReactNode
  suffix?: ReactNode
}) {
  const [focused, setFocused] = useState(false)
  const shown = Number.isFinite(value) ? (focused ? String(value) : grouped.format(value)) : ''
  return (
    <div data-slot="amount-input" className="relative flex w-full items-center">
      {prefix && (
        <span
          aria-hidden="true"
          className="pointer-events-none absolute left-3 text-sm text-muted-foreground"
        >
          {prefix}
        </span>
      )}
      <input
        type="text"
        inputMode="numeric"
        autoComplete="off"
        className={cn(
          inputClasses,
          controlHeight,
          'tabular-nums',
          prefix ? 'pl-7' : undefined,
          suffix ? 'pr-24' : undefined,
          className,
        )}
        value={shown}
        onFocus={(event) => {
          setFocused(true)
          onFocus?.(event)
        }}
        onBlur={(event) => {
          setFocused(false)
          onBlur?.(event)
        }}
        onChange={(event) => {
          const digits = event.target.value.replace(/[^\d]/g, '')
          onValueChange(digits === '' ? Number.NaN : Number(digits))
        }}
        {...props}
      />
      {suffix && (
        <span
          aria-hidden="true"
          className="pointer-events-none absolute right-3 text-sm text-muted-foreground"
        >
          {suffix}
        </span>
      )}
    </div>
  )
}
