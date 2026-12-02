import { useId, type ReactNode } from 'react'

import { cn } from '../cn'

export interface MeterThresholds {
  /** From this value up the bar turns amber ("getting close"). */
  warn?: number
  /** From this value up the bar turns red ("at or over the limit"). */
  danger?: number
}

const toneClasses = {
  ok: { bar: 'bg-success', text: 'text-muted-foreground' },
  warn: { bar: 'bg-warning', text: 'text-warning-subtle-foreground' },
  danger: { bar: 'bg-destructive', text: 'text-destructive-subtle-foreground' },
} as const

type MeterTone = keyof typeof toneClasses

function meterTone(value: number, thresholds: MeterThresholds): MeterTone {
  if (thresholds.danger !== undefined && value >= thresholds.danger) return 'danger'
  if (thresholds.warn !== undefined && value >= thresholds.warn) return 'warn'
  return 'ok'
}

/**
 * How much of a budget is used: AI budget, tokens, requests. A labelled `meter` (role=meter) with
 * the value as words ("$12 of $50 used"), and the bar coloured by thresholds: ok, warn, danger.
 * The state is also written next to the value when it isn't ok, so colour is never the only cue;
 * give `stateText.ok` to say it when it is ok too ("OK · 12% used").
 */
export function Meter({
  label,
  value,
  max,
  valueText,
  thresholds = { warn: max * 0.75, danger: max },
  stateText = { warn: 'Getting close', danger: 'Limit reached' },
  className,
}: {
  label: ReactNode
  value: number
  max: number
  /** The value in words, shown and read out ("12,400 of 50,000 tokens"). */
  valueText: string
  thresholds?: MeterThresholds
  stateText?: { ok?: string; warn?: string; danger?: string }
  className?: string
}) {
  const id = useId()
  const clamped = Math.min(max, Math.max(0, value))
  const percent = max > 0 ? (clamped / max) * 100 : 0
  const tone = meterTone(value, thresholds)
  const state = stateText[tone]
  return (
    <div data-slot="meter" data-tone={tone} className={cn('grid gap-2', className)}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 text-sm">
        <span id={`${id}-label`} className="font-medium text-foreground">
          {label}
        </span>
        <span className={cn('tabular-nums', toneClasses[tone].text)}>
          {state && <span className="font-medium">{state} · </span>}
          {valueText}
        </span>
      </div>
      <div
        role="meter"
        aria-labelledby={`${id}-label`}
        aria-valuemin={0}
        aria-valuemax={max}
        aria-valuenow={clamped}
        aria-valuetext={state ? `${valueText}. ${state}` : valueText}
        className="h-2 w-full overflow-hidden rounded-full bg-secondary"
      >
        <div
          data-slot="meter-indicator"
          className={cn('h-full rounded-full transition-[width]', toneClasses[tone].bar)}
          style={{ width: `${String(percent)}%` }}
        />
      </div>
    </div>
  )
}
