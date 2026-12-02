import { EyeIcon, EyeOffIcon } from 'lucide-react'
import { useId, useState, type ComponentProps } from 'react'

import { cn } from '../cn'
import { controlHeight, focusRing, inputClasses } from './styles'

/** Characters as the API counts them: code points after NFKC (see features/invites/api.ts). */
function passwordLength(value: string): number {
  return value.normalize('NFKC').replace(/[\uD800-\uDBFF][\uDC00-\uDFFF]/g, '_').length
}

type Level = 0 | 1 | 2 | 3 | 4

/**
 * How far past the policy's minimum length a password is. The policy (NIST SP 800-63B) is about
 * length, so the meter is too: under the minimum is "too short"; each 4 characters past it is a
 * step up. It never blocks: the form's own check (`passwordProblem`) decides.
 */
function strength(length: number, min: number): Level {
  if (length === 0) return 0
  if (length < min) return 1
  if (length < min + 4) return 2
  if (length < min + 8) return 3
  return 4
}

const levelText = ['', 'Too short', 'Long enough', 'Good', 'Strong'] as const
const levelBar = ['', 'bg-destructive', 'bg-warning', 'bg-success', 'bg-success'] as const

export type PasswordInputProps = Omit<ComponentProps<'input'>, 'type'> & {
  /** Show a strength meter for a new password, with the policy's minimum length (the API sends it). */
  strength?: { min: number }
  showLabel?: string
}

/**
 * A password field with an eye button inside it that shows or hides what was typed. The button
 * is a toggle (`aria-pressed`) named "Show password", so its state is read out; it is a normal
 * Tab stop after the field. Optional strength meter for new passwords, tied to the field with
 * `aria-describedby`. Works inside `FormField` (it keeps the field's id and descriptions).
 */
export function PasswordInput({
  className,
  strength: policy,
  showLabel = 'Show password',
  id: ownId,
  'aria-describedby': describedBy,
  value,
  defaultValue,
  onChange,
  ...props
}: PasswordInputProps) {
  const generated = useId()
  const id = ownId ?? generated
  const meterId = `${generated}-strength`
  const [shown, setShown] = useState(false)
  const [own, setOwn] = useState(typeof defaultValue === 'string' ? defaultValue : '')
  const current = typeof value === 'string' ? value : own
  const level = policy ? strength(passwordLength(current), policy.min) : 0
  const remaining = policy ? policy.min - passwordLength(current) : 0

  return (
    <div data-slot="password-input" className="grid gap-2">
      <div className="relative">
        <input
          id={id}
          type={shown ? 'text' : 'password'}
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          value={value}
          defaultValue={defaultValue}
          onChange={(event) => {
            setOwn(event.target.value)
            onChange?.(event)
          }}
          aria-describedby={
            [describedBy, policy ? meterId : null].filter(Boolean).join(' ') || undefined
          }
          className={cn(inputClasses, controlHeight, 'pr-12', className)}
          {...props}
        />
        <button
          type="button"
          aria-pressed={shown}
          aria-controls={id}
          aria-label={showLabel}
          disabled={props.disabled}
          onClick={() => {
            setShown((now) => !now)
          }}
          className={cn(
            'absolute top-1/2 right-1 inline-flex size-9 -translate-y-1/2 cursor-pointer items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-hover hover:text-foreground disabled:pointer-events-none md:size-8',
            focusRing,
            'focus-visible:ring-offset-0',
          )}
        >
          {shown ? (
            <EyeOffIcon aria-hidden="true" className="size-4" />
          ) : (
            <EyeIcon aria-hidden="true" className="size-4" />
          )}
        </button>
      </div>
      {policy && (
        <div className="grid gap-1.5" data-level={level}>
          <div aria-hidden="true" className="grid grid-cols-4 gap-1">
            {[1, 2, 3, 4].map((step) => (
              <span
                key={step}
                className={cn(
                  'h-1 rounded-full transition-colors',
                  level >= step ? levelBar[level] : 'bg-secondary',
                )}
              />
            ))}
          </div>
          <p id={meterId} className="text-xs text-muted-foreground">
            {level === 0
              ? `Use at least ${String(policy.min)} characters.`
              : level === 1
                ? `${levelText[1]}: ${String(remaining)} more ${remaining === 1 ? 'character' : 'characters'}.`
                : `${levelText[level]}.`}
          </p>
        </div>
      )}
    </div>
  )
}
