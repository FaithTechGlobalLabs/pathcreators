import { cloneElement, useId, type ReactElement, type ReactNode } from 'react'

import { cn } from '../cn'
import { Label } from './label'

export interface FormFieldProps {
  label: ReactNode
  /** One short sentence that helps the person fill the field in. */
  description?: ReactNode
  /** What is wrong and how to fix it (voice guide §1.4). Marks the control invalid. */
  error?: ReactNode
  /** Adds "(required)" to the label and `aria-required` to the control. */
  required?: boolean
  /** `inline` puts a checkbox before its label. */
  layout?: 'stacked' | 'inline'
  className?: string
  /** Exactly one control: Input, Textarea, Checkbox... It receives id and ARIA props. */
  children: ReactElement<ControlProps>
}

/** The props FormField wires onto its control. The child's own values are kept and merged. */
interface ControlProps {
  id?: string
  'aria-describedby'?: string
  'aria-invalid'?: boolean | 'true' | 'false'
  'aria-required'?: boolean | 'true' | 'false'
}

/**
 * A labelled form control with its help text and error, wired up for screen readers: the label
 * points at the control, the control is described by the help text and the error, and the
 * error is announced when it appears (`role="alert"`, WCAG 3.3.1 and 4.1.3).
 */
export function FormField({
  label,
  description,
  error,
  required = false,
  layout = 'stacked',
  className,
  children,
}: FormFieldProps) {
  const generatedId = useId()
  const own = children.props
  // A child that brings its own id keeps it, and the label follows it.
  const id = own.id ?? generatedId
  const descriptionId = `${generatedId}-description`
  const errorId = `${generatedId}-error`
  const invalid = error !== undefined && error !== null && error !== false
  // Our help text and error are added to whatever the child already points at.
  const describedBy = [
    own['aria-describedby'],
    description ? descriptionId : null,
    invalid ? errorId : null,
  ]
    .filter(Boolean)
    .join(' ')

  const control = cloneElement(children, {
    id,
    'aria-describedby': describedBy || undefined,
    'aria-invalid': invalid ? true : own['aria-invalid'],
    'aria-required': required ? true : own['aria-required'],
  })
  const labelNode = (
    <Label htmlFor={id}>
      {label}
      {required && <span className="font-normal text-muted-foreground"> (required)</span>}
    </Label>
  )
  const help = (
    <>
      {description && (
        <p id={descriptionId} className="text-sm text-muted-foreground">
          {description}
        </p>
      )}
      {/* An alert, so screen readers say the error the moment it appears, even when focus is
          already in the field (typing, then Enter) and nothing else would read it out. */}
      {invalid && (
        <p id={errorId} role="alert" className="text-sm font-medium text-destructive">
          {error}
        </p>
      )}
    </>
  )

  if (layout === 'inline') {
    return (
      <div data-slot="form-field" className={cn('flex items-start gap-3', className)}>
        <div className="flex h-5 items-center">{control}</div>
        <div className="grid gap-1.5">
          {labelNode}
          {help}
        </div>
      </div>
    )
  }
  return (
    <div data-slot="form-field" className={cn('grid gap-2', className)}>
      {labelNode}
      {control}
      {help}
    </div>
  )
}
