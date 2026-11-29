import { useId, type ReactNode } from 'react'

import { cn } from '../../components/cn'
import { Checkbox } from '../../components/ui/checkbox'
import { Label } from '../../components/ui/label'
import { focusRing } from '../../components/ui/styles'

export interface Choice<T extends string> {
  value: T
  label: string
  hint?: string | null
}

interface GroupProps {
  legend: ReactNode
  description?: ReactNode
  error?: string
  required?: boolean
}

const optionCard = cn(
  'flex min-h-11 cursor-pointer items-start gap-3 rounded-lg border bg-card p-4',
  'has-[:checked]:border-primary has-[[data-state=checked]]:border-primary',
)

/** A fieldset whose legend names the question, with help text and an error for the group. */
function Group({
  legend,
  description,
  error,
  required,
  children,
}: GroupProps & { children: ReactNode }) {
  const id = useId()
  const describedBy = [description ? `${id}-description` : null, error ? `${id}-error` : null]
    .filter(Boolean)
    .join(' ')
  return (
    <fieldset className="grid gap-3" aria-describedby={describedBy || undefined}>
      <legend className="mb-1 text-lg font-semibold">
        {legend}
        {required && <span className="text-sm font-normal text-muted-foreground"> (required)</span>}
      </legend>
      {description && (
        <p id={`${id}-description`} className="text-muted-foreground">
          {description}
        </p>
      )}
      {error && (
        <p id={`${id}-error`} role="alert" className="text-sm font-medium text-destructive">
          {error}
        </p>
      )}
      {children}
    </fieldset>
  )
}

/** Pick one: native radio buttons in tappable cards (arrow keys move between them). */
export function RadioChoices<T extends string>({
  name,
  choices,
  value,
  onChange,
  disabled,
  ...group
}: GroupProps & {
  name: string
  choices: Choice<T>[]
  value: T | null
  onChange: (value: T) => void
  disabled?: boolean
}) {
  const id = useId()
  return (
    <Group {...group}>
      <div className="grid gap-2">
        {choices.map((choice) => {
          const inputId = `${id}-${choice.value}`
          return (
            <label key={choice.value} htmlFor={inputId} className={optionCard}>
              <input
                id={inputId}
                type="radio"
                name={name}
                value={choice.value}
                checked={value === choice.value}
                disabled={disabled}
                aria-invalid={group.error ? true : undefined}
                aria-describedby={choice.hint ? `${inputId}-hint` : undefined}
                onChange={() => {
                  onChange(choice.value)
                }}
                className={cn('mt-0.5 size-5 shrink-0 accent-primary', focusRing)}
              />
              <span className="grid gap-1">
                <span className="font-medium">{choice.label}</span>
                {choice.hint && (
                  <span id={`${inputId}-hint`} className="text-sm text-muted-foreground">
                    {choice.hint}
                  </span>
                )}
              </span>
            </label>
          )
        })}
      </div>
    </Group>
  )
}

/** Pick any number: the shared Checkbox in tappable cards. */
export function CheckboxChoices<T extends string>({
  choices,
  value,
  onChange,
  disabled,
  ...group
}: GroupProps & {
  choices: Choice<T>[]
  value: T[]
  onChange: (value: T[]) => void
  disabled?: boolean
}) {
  const id = useId()
  return (
    <Group {...group}>
      <div className="grid gap-2 sm:grid-cols-2">
        {choices.map((choice) => {
          const inputId = `${id}-${choice.value}`
          const checked = value.includes(choice.value)
          return (
            <div key={choice.value} className={optionCard}>
              <Checkbox
                id={inputId}
                checked={checked}
                disabled={disabled}
                aria-invalid={group.error ? true : undefined}
                aria-describedby={choice.hint ? `${inputId}-hint` : undefined}
                className="mt-0.5"
                onCheckedChange={(next) => {
                  onChange(
                    next === true
                      ? [...value, choice.value]
                      : value.filter((v) => v !== choice.value),
                  )
                }}
              />
              <span className="grid gap-1">
                <Label htmlFor={inputId} className="cursor-pointer font-medium">
                  {choice.label}
                </Label>
                {choice.hint && (
                  <span id={`${inputId}-hint`} className="text-sm text-muted-foreground">
                    {choice.hint}
                  </span>
                )}
              </span>
            </div>
          )
        })}
      </div>
    </Group>
  )
}
