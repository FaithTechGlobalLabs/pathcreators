import { useEffect, useRef, type ClipboardEvent, type KeyboardEvent } from 'react'

import { cn } from '../cn'
import { focusRing } from './styles'

export interface OtpInputProps {
  /** The digits typed so far (controlled). */
  value: string
  onChange: (value: string) => void
  /** Called once every box is filled. */
  onComplete?: (value: string) => void
  length?: number
  /** The group's accessible name ("6-digit code from the email"). */
  label?: string
  /** Or name the group with a visible element. */
  'aria-labelledby'?: string
  'aria-describedby'?: string
  'aria-invalid'?: boolean | 'true' | 'false'
  /** The first box's id (FormField's label points at it). */
  id?: string
  /** Submitted with a form as one value. */
  name?: string
  disabled?: boolean
  autoFocus?: boolean
  className?: string
}

const digitsOnly = (text: string) => text.replace(/\D/g, '')

/**
 * A one-time code in separate boxes (six by default). Type and focus moves on; Backspace goes
 * back; arrow keys, Home and End move; pasting a whole code (or the phone's suggested code)
 * fills every box. One named group, each box "Digit 2 of 6", and one Tab stop (the box to
 * type into next). The boxes shrink to fit a 320px screen. Keeps `autocomplete="one-time-code"`
 * and the numeric keypad.
 */
export function OtpInput({
  value,
  onChange,
  onComplete,
  length = 6,
  label = 'Code',
  'aria-labelledby': labelledBy,
  'aria-describedby': describedBy,
  'aria-invalid': invalid,
  id,
  name,
  disabled = false,
  autoFocus = false,
  className,
}: OtpInputProps) {
  const refs = useRef<(HTMLInputElement | null)[]>([])
  const digits = digitsOnly(value).slice(0, length)
  // The value as of the last change, for focus handlers that run before the next render.
  const latest = useRef(digits)
  useEffect(() => {
    latest.current = digits
  }, [digits])
  const focusBox = (index: number) => {
    const box = refs.current[Math.max(0, Math.min(length - 1, index))]
    box?.focus()
    box?.select()
  }

  const commit = (next: string, focusIndex: number) => {
    const clean = digitsOnly(next).slice(0, length)
    latest.current = clean
    onChange(clean)
    focusBox(focusIndex)
    if (clean.length === length && clean !== digits) onComplete?.(clean)
  }

  /** Put `text` into the boxes starting at `index`. */
  const fill = (index: number, text: string) => {
    const incoming = digitsOnly(text)
    if (!incoming) return
    // A whole code always starts at the first box (a paste, or the phone's suggestion).
    const start = incoming.length >= length ? 0 : Math.min(index, digits.length)
    const next = (digits.slice(0, start) + incoming).slice(0, length)
    commit(next, Math.min(next.length, length - 1))
  }

  const onKeyDown = (index: number, event: KeyboardEvent<HTMLInputElement>) => {
    switch (event.key) {
      case 'Backspace': {
        event.preventDefault()
        if (index < digits.length) {
          commit(digits.slice(0, index) + digits.slice(index + 1), index)
        } else if (index > 0) {
          commit(digits.slice(0, index - 1), index - 1)
        }
        break
      }
      case 'Delete': {
        event.preventDefault()
        commit(digits.slice(0, index) + digits.slice(index + 1), index)
        break
      }
      case 'ArrowLeft':
        event.preventDefault()
        focusBox(index - 1)
        break
      case 'ArrowRight':
        event.preventDefault()
        focusBox(Math.min(index + 1, digits.length))
        break
      case 'Home':
        event.preventDefault()
        focusBox(0)
        break
      case 'End':
        event.preventDefault()
        focusBox(Math.min(digits.length, length - 1))
        break
    }
  }

  const half = length % 2 === 0 ? length / 2 : -1
  return (
    <div
      role="group"
      data-slot="otp-input"
      aria-label={labelledBy ? undefined : label}
      aria-labelledby={labelledBy}
      aria-describedby={describedBy}
      className={cn('flex w-full max-w-[22rem] items-center gap-1.5 sm:gap-2', className)}
    >
      {Array.from({ length }, (_, i) => (
        <span key={i} className="contents">
          {i === half && <span aria-hidden="true" className="h-px w-2 shrink-0 bg-border-strong" />}
          <input
            ref={(el) => {
              refs.current[i] = el
            }}
            id={i === 0 ? id : undefined}
            name={i === 0 ? name : undefined}
            value={digits[i] ?? ''}
            disabled={disabled}
            // One Tab stop: the box to type into next. Every box being a Tab stop, while focus
            // on a box past the first empty one is sent back to it, made empty boxes a trap
            // (WCAG 2.1.2). Arrow keys, Home and End move between boxes.
            tabIndex={i === Math.min(digits.length, length - 1) ? 0 : -1}
            autoFocus={autoFocus && i === 0}
            inputMode="numeric"
            pattern="[0-9]*"
            autoComplete={i === 0 ? 'one-time-code' : 'off'}
            maxLength={i === 0 ? length : 1}
            aria-label={`Digit ${String(i + 1)} of ${String(length)}`}
            aria-invalid={invalid}
            aria-describedby={describedBy}
            onFocus={(event) => {
              // Always type into the first empty box, so the code can't get gaps.
              if (i > latest.current.length) focusBox(latest.current.length)
              else event.currentTarget.select()
            }}
            onKeyDown={(event) => {
              onKeyDown(i, event)
            }}
            onPaste={(event: ClipboardEvent<HTMLInputElement>) => {
              event.preventDefault()
              fill(i, event.clipboardData.getData('text'))
            }}
            onChange={(event) => {
              const typed = event.target.value
              // One new digit replaces this box; more (an autofilled code) fills from here.
              const incoming = typed.length > 1 ? typed.replace(digits[i] ?? '', '') : typed
              if (digitsOnly(typed).length > 1) fill(i, typed)
              else if (digitsOnly(incoming)) {
                const next = digits.slice(0, i) + digitsOnly(incoming) + digits.slice(i + 1)
                commit(next, i + 1)
              }
            }}
            className={cn(
              'h-12 w-0 max-w-12 min-w-0 flex-1 basis-0 rounded-md border border-input bg-background text-center font-mono text-lg font-medium text-foreground tabular-nums caret-transparent transition-[border-color]',
              'selection:bg-transparent disabled:cursor-not-allowed disabled:border-border disabled:bg-subtle disabled:text-muted-foreground',
              'aria-invalid:border-destructive',
              focusRing,
            )}
          />
        </span>
      ))}
    </div>
  )
}
