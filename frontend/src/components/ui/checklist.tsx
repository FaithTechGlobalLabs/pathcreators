import { CheckIcon } from 'lucide-react'
import { useId, type ReactNode } from 'react'

import { cn } from '../cn'
import { Checkbox } from './checkbox'
import { Label } from './label'

export interface ChecklistItem {
  id: string
  label: ReactNode
  description?: ReactNode
  done: boolean
}

export interface ChecklistProps {
  /** What the list is for, e.g. "Get your team ready". */
  label: ReactNode
  items: ChecklistItem[]
  /** Makes each item a checkbox. Without it the list only shows progress. */
  onCheckedChange?: (id: string, done: boolean) => void
  className?: string
}

/**
 * A list of steps with a "2 of 4 done" summary. Interactive (checkboxes in a fieldset) when
 * `onCheckedChange` is given, otherwise a read-only status list whose state is spoken as text,
 * not only shown by an icon.
 */
export function Checklist({ label, items, onCheckedChange, className }: ChecklistProps) {
  const id = useId()
  const done = items.filter((item) => item.done).length
  const summary = (
    <p id={`${id}-summary`} className="text-sm text-muted-foreground">
      {done} of {items.length} done
    </p>
  )

  if (onCheckedChange) {
    return (
      <fieldset
        data-slot="checklist"
        aria-describedby={`${id}-summary`}
        className={cn('grid gap-3', className)}
      >
        <legend className="mb-1 font-medium">{label}</legend>
        {summary}
        <ul className="grid gap-3">
          {items.map((item) => {
            const itemId = `${id}-${item.id}`
            return (
              <li key={item.id} className="flex items-start gap-3">
                <Checkbox
                  id={itemId}
                  checked={item.done}
                  aria-describedby={item.description ? `${itemId}-description` : undefined}
                  onCheckedChange={(checked) => {
                    onCheckedChange(item.id, checked === true)
                  }}
                  className="mt-0.5"
                />
                <div className="grid gap-1">
                  <Label
                    htmlFor={itemId}
                    className={cn(
                      'leading-snug',
                      item.done && 'text-muted-foreground line-through',
                    )}
                  >
                    {item.label}
                  </Label>
                  {item.description && (
                    <p id={`${itemId}-description`} className="text-sm text-muted-foreground">
                      {item.description}
                    </p>
                  )}
                </div>
              </li>
            )
          })}
        </ul>
      </fieldset>
    )
  }

  return (
    <div data-slot="checklist" className={cn('grid gap-3', className)}>
      <p id={`${id}-label`} className="font-medium">
        {label}
      </p>
      {summary}
      <ul aria-labelledby={`${id}-label`} className="grid gap-3">
        {items.map((item) => (
          <li key={item.id} className="flex items-start gap-3">
            <span
              aria-hidden="true"
              className={cn(
                'mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full',
                item.done ? 'bg-success text-success-foreground' : 'border border-input',
              )}
            >
              {item.done && <CheckIcon className="size-3.5" />}
            </span>
            <div className="grid gap-1">
              <span className="text-sm leading-snug font-medium">
                <span className="sr-only">{item.done ? 'Done: ' : 'To do: '}</span>
                {item.label}
              </span>
              {item.description && (
                <span className="text-sm text-muted-foreground">{item.description}</span>
              )}
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}
