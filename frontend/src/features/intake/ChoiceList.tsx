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
  /** Optional groups say so after the legend; required is the default (audit E-15). */
  optional?: boolean
}

const optionCard = cn(
  'flex min-h-11 cursor-pointer items-start gap-3 rounded-lg border bg-card px-4 py-3 transition-colors hover:bg-hover',
  'has-[:checked]:border-primary has-[:checked]:bg-surface-raised has-[[data-state=checked]]:border-primary',
)

/** A fieldset whose legend names the question, with help text and an error for the group. */
function Group({
  legend,
  description,
  error,
  optional,
  children,
}: GroupProps & { children: ReactNode }) {
  const id = useId()
  const describedBy = [description ? `${id}-description` : null, error ? `${id}-error` : null]
    .filter(Boolean)
    .join(' ')
  return (
    <fieldset className="grid gap-3" aria-describedby={describedBy || undefined}>
      <legend className="mb-1 type-h3">
        {legend}
        {optional && <span className="text-sm font-normal text-muted-foreground"> (optional)</span>}
      </legend>
      {description && (
        <p id={`${id}-description`} className="-mt-2 text-sm text-muted-foreground">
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

export interface CompactChoice<T extends string> extends Choice<T> {
  /** Which sub-list it goes in ("Works with Creator"). */
  group: string
}

/**
 * Pick one from a longer list (the laptop step, audit E-07): dense 44px rows in labelled
 * sub-lists, native radios (one Tab stop, arrows move), and an option's hint only once it is
 * picked, so the list stays short.
 */
export function CompactRadioList<T extends string>({
  name,
  choices,
  value,
  onChange,
  ...group
}: GroupProps & {
  name: string
  choices: CompactChoice<T>[]
  value: T | null
  onChange: (value: T) => void
}) {
  const id = useId()
  const groups = [...new Set(choices.map((c) => c.group))]
  return (
    <Group {...group}>
      <div className="grid gap-4">
        {groups.map((title, g) => (
          <div
            key={title}
            role="group"
            aria-labelledby={`${id}-g${String(g)}`}
            className="grid gap-1.5"
          >
            <p id={`${id}-g${String(g)}`} className="text-xs font-medium text-muted-foreground">
              {title}
            </p>
            <div className="grid divide-y overflow-hidden rounded-lg border bg-card">
              {choices
                .filter((c) => c.group === title)
                .map((choice) => {
                  const inputId = `${id}-${choice.value}`
                  const checked = value === choice.value
                  return (
                    <label
                      key={choice.value}
                      htmlFor={inputId}
                      className={cn(
                        'flex min-h-11 cursor-pointer items-start gap-3 px-3 py-2.5 transition-colors hover:bg-hover',
                        'has-[:checked]:bg-surface-raised has-[:checked]:shadow-[inset_3px_0_0_hsl(var(--primary))]',
                      )}
                    >
                      <input
                        id={inputId}
                        type="radio"
                        name={name}
                        value={choice.value}
                        checked={checked}
                        aria-invalid={group.error ? true : undefined}
                        aria-describedby={checked && choice.hint ? `${inputId}-hint` : undefined}
                        onChange={() => {
                          onChange(choice.value)
                        }}
                        className={cn('mt-0.5 size-5 shrink-0 accent-primary', focusRing)}
                      />
                      <span className="grid gap-0.5">
                        <span className="text-sm font-medium">{choice.label}</span>
                        {checked && choice.hint && (
                          <span id={`${inputId}-hint`} className="text-sm text-muted-foreground">
                            {choice.hint}
                          </span>
                        )}
                      </span>
                    </label>
                  )
                })}
            </div>
          </div>
        ))}
      </div>
    </Group>
  )
}
