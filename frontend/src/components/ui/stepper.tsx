import { CheckIcon, TriangleAlertIcon } from 'lucide-react'
import type { ReactNode } from 'react'

import { cn } from '../cn'
import { focusRing } from './styles'
import { useMediaQuery } from './use-media-query'

export type StepState = 'complete' | 'current' | 'upcoming' | 'attention'

export interface Step {
  id: string
  label: ReactNode
  /** Overrides the state worked out from the position (e.g. `attention` for missing answers). */
  state?: StepState
}

const spoken: Record<StepState, string> = {
  complete: 'done',
  current: 'current step',
  upcoming: 'to do',
  attention: 'needs attention',
}

/**
 * Where you are in a multi-step task (the intake). Desktop: every step in a row with its state.
 * Phones: "Step 2 of 5 · Label" and a segmented bar. An ordered list named by `label`; the
 * current step has `aria-current="step"` and each step says its state in words. With
 * `onStepClick`, finished and flagged steps are buttons (from `sm` up), so people can go back
 * and fix them.
 */
export function Stepper({
  steps,
  current,
  label = 'Steps',
  onStepClick,
  className,
}: {
  steps: Step[]
  /** Index of the current step (0-based). */
  current: number
  label?: string
  onStepClick?: (index: number) => void
  className?: string
}) {
  const states = steps.map((step, i): StepState => {
    if (step.state) return step.state
    if (i < current) return 'complete'
    if (i === current) return 'current'
    return 'upcoming'
  })
  const currentStep = steps[current]
  // The full list is only on screen from `sm`: below it, its buttons would be invisible stops.
  const wide = useMediaQuery('(min-width: 40rem)')
  return (
    <div data-slot="stepper" className={cn('w-full', className)}>
      {/* Phones: compact summary + segmented bar. */}
      <div className="grid gap-2 sm:hidden" aria-hidden="true">
        <p className="text-sm">
          <span className="text-muted-foreground">
            Step {current + 1} of {steps.length}
          </span>
          {currentStep && (
            <span className="font-medium text-foreground"> · {currentStep.label}</span>
          )}
        </p>
        <div className="flex gap-1">
          {states.map((state, i) => (
            <span
              key={steps[i]?.id ?? i}
              className={cn(
                'h-1 flex-1 rounded-full',
                state === 'complete' && 'bg-primary',
                state === 'current' && 'bg-foreground',
                state === 'upcoming' && 'bg-secondary',
                state === 'attention' && 'bg-warning',
              )}
            />
          ))}
        </div>
      </div>
      {/* The list: visible from sm, and the only version screen readers get. */}
      <ol aria-label={label} className="max-sm:sr-only sm:flex sm:items-center sm:gap-2">
        {steps.map((step, i) => {
          const state = states[i] ?? 'upcoming'
          const clickable = onStepClick && wide && i !== current && state !== 'upcoming'
          const body = (
            <>
              <span
                aria-hidden="true"
                className={cn(
                  'flex size-6 shrink-0 items-center justify-center rounded-full border text-xs font-semibold tabular-nums [&_svg]:size-3.5',
                  state === 'complete' && 'border-transparent bg-primary text-primary-foreground',
                  state === 'current' && 'border-foreground bg-foreground text-background',
                  state === 'upcoming' && 'border-border-strong text-muted-foreground',
                  state === 'attention' &&
                    'border-warning-border bg-warning-subtle text-warning-subtle-foreground',
                )}
              >
                {state === 'complete' ? (
                  <CheckIcon />
                ) : state === 'attention' ? (
                  <TriangleAlertIcon />
                ) : (
                  i + 1
                )}
              </span>
              <span
                className={cn(
                  'text-sm whitespace-nowrap',
                  state === 'current' ? 'font-medium text-foreground' : 'text-muted-foreground',
                )}
              >
                {step.label}
                <span className="sr-only">, {spoken[state]}</span>
              </span>
            </>
          )
          return (
            <li
              key={step.id}
              aria-current={state === 'current' ? 'step' : undefined}
              data-state={state}
              className="flex min-w-0 items-center gap-2 sm:flex-1 sm:last:flex-none"
            >
              {clickable ? (
                <button
                  type="button"
                  onClick={() => {
                    onStepClick(i)
                  }}
                  className={cn(
                    'inline-flex cursor-pointer items-center gap-2 rounded-md py-1 pr-1.5 transition-colors hover:[&>span:last-child]:text-foreground',
                    focusRing,
                  )}
                >
                  {body}
                </button>
              ) : (
                <span className="inline-flex items-center gap-2 py-1">{body}</span>
              )}
              {i < steps.length - 1 && (
                <span
                  aria-hidden="true"
                  className={cn(
                    'hidden h-px min-w-4 flex-1 sm:block',
                    state === 'complete' ? 'bg-primary' : 'bg-border-strong',
                  )}
                />
              )}
            </li>
          )
        })}
      </ol>
    </div>
  )
}
