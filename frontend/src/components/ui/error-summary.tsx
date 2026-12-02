import { CircleAlertIcon } from 'lucide-react'
import { useEffect, useId, useRef, type ReactNode } from 'react'

import { cn } from '../cn'
import { focusRing } from './styles'

export interface FieldError {
  /** The id of the field with the problem (FormField uses the control's id). */
  fieldId: string
  message: ReactNode
}

/**
 * After a submit with several problems: a list at the top of the form that links to each field.
 * It takes focus when it appears (so it is read out, and Tab goes on into the list); following a
 * link focuses that field. Pair it with each field's own error (FormField `error`).
 */
export function ErrorSummary({
  errors,
  title = 'Fix these to continue',
  focusOnMount = true,
  className,
}: {
  errors: FieldError[]
  title?: ReactNode
  focusOnMount?: boolean
  className?: string
}) {
  const ref = useRef<HTMLDivElement>(null)
  const titleId = useId()
  const count = errors.length
  useEffect(() => {
    if (focusOnMount && count > 0) ref.current?.focus()
  }, [focusOnMount, count])
  if (count === 0) return null
  return (
    <div
      ref={ref}
      tabIndex={-1}
      data-slot="error-summary"
      aria-labelledby={titleId}
      role="group"
      className={cn(
        'grid gap-2 rounded-lg border border-destructive-border bg-destructive-subtle px-4 py-3 text-sm outline-hidden',
        'focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background',
        className,
      )}
    >
      <p id={titleId} className="flex items-center gap-2 font-semibold text-foreground">
        <CircleAlertIcon aria-hidden="true" className="size-4 text-destructive-subtle-foreground" />
        {title}
      </p>
      <ul className="grid gap-1 pl-6">
        {errors.map((error) => (
          <li key={error.fieldId}>
            <a
              href={`#${error.fieldId}`}
              onClick={(event) => {
                const field = document.getElementById(error.fieldId)
                if (!field) return
                event.preventDefault()
                field.focus()
                // jsdom has no scrollIntoView.
                if ('scrollIntoView' in field) field.scrollIntoView({ block: 'center' })
              }}
              className={cn(
                'rounded-sm text-destructive-subtle-foreground underline underline-offset-4',
                focusRing,
              )}
            >
              {error.message}
            </a>
          </li>
        ))}
      </ul>
    </div>
  )
}
