import {
  ArrowRightIcon,
  CircleAlertIcon,
  CircleCheckIcon,
  CoffeeIcon,
  TriangleAlertIcon,
  type LucideIcon,
} from 'lucide-react'
import { Link } from 'react-router'

import { cn } from '../../../components/cn'
import { buttonVariants } from '../../../components/ui/button-variants'
import { Skeleton } from '../../../components/ui/skeleton'
import { SectionLink } from '../layout/SectionLink'
import type { NextStep, NextStepTone } from './next-step'

const TONES: Record<NextStepTone, { Icon: LucideIcon; tile: string; card: string }> = {
  danger: {
    Icon: CircleAlertIcon,
    tile: 'bg-destructive text-destructive-foreground',
    card: 'border-destructive-border bg-destructive-subtle',
  },
  warning: {
    Icon: TriangleAlertIcon,
    tile: 'bg-warning text-warning-foreground',
    card: 'border-warning-border bg-warning-subtle',
  },
  action: {
    Icon: ArrowRightIcon,
    tile: 'bg-foreground text-background',
    card: 'border-border-strong bg-surface-raised shadow-e1',
  },
  success: {
    Icon: CircleCheckIcon,
    tile: 'bg-success text-success-foreground',
    card: 'border-success-border bg-success-subtle',
  },
  neutral: {
    Icon: CoffeeIcon,
    tile: 'bg-muted text-foreground',
    card: 'bg-card',
  },
}

/**
 * "Your next step": the one thing to do now, at the top of the Overview (audit T-01). Its tone
 * says how urgent it is (a failed deploy is red, a checklist step is plain); the words say it
 * too, so colour is never the only cue. Changes are read out politely.
 */
export function NextStepCard({ step }: { step: NextStep | undefined }) {
  return (
    <section aria-labelledby="next-step-heading" aria-live="polite" className="min-w-0">
      {step === undefined ? (
        <div aria-busy="true" className="grid gap-3 rounded-xl border bg-card p-5 sm:p-6">
          <h2 id="next-step-heading" className="type-label text-muted-foreground">
            Your next step
          </h2>
          <span className="sr-only" role="status">
            Working out your next step…
          </span>
          <Skeleton className="h-7 w-2/3" />
          <Skeleton className="h-4 w-full max-w-xl" />
          <Skeleton className="h-10 w-44" />
        </div>
      ) : (
        <Card step={step} />
      )}
    </section>
  )
}

function Card({ step }: { step: NextStep }) {
  const tone = TONES[step.tone]
  return (
    <div
      data-testid="next-step"
      data-kind={step.kind}
      data-tone={step.tone}
      className={cn(
        'grid gap-4 rounded-xl border p-5 sm:grid-cols-[auto_minmax(0,1fr)_auto] sm:items-center sm:gap-6 sm:p-6',
        tone.card,
      )}
    >
      <span
        aria-hidden="true"
        className={cn(
          'flex size-11 shrink-0 items-center justify-center rounded-lg [&_svg]:size-5',
          tone.tile,
        )}
      >
        <tone.Icon />
      </span>
      <div className="grid min-w-0 gap-1.5">
        <h2 id="next-step-heading" className="type-label text-muted-foreground">
          Your next step
        </h2>
        <p className="type-h2 text-foreground">{step.title}</p>
        <p className="max-w-prose text-[0.9375rem] leading-6 text-muted-foreground">{step.text}</p>
      </div>
      {step.action?.path ? (
        <Link
          to={step.action.path}
          className={cn(
            buttonVariants({ size: 'lg' }),
            'w-full text-center whitespace-normal no-underline sm:w-auto',
          )}
        >
          {step.action.label}
        </Link>
      ) : (
        step.action && (
          <SectionLink
            to={step.action.section}
            className={cn(
              buttonVariants({ size: 'lg' }),
              'w-full text-center whitespace-normal no-underline sm:w-auto',
            )}
          >
            {step.action.label}
          </SectionLink>
        )
      )}
    </div>
  )
}
