import { CircleCheckIcon, InfoIcon, TriangleAlertIcon } from 'lucide-react'

import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import type { Capacity, CapacityCheck } from './api'
import { formatNumber } from './format'

/**
 * EVT-02: will FaithTech's AI (Claude) and design (Mobbin) accounts cope with this event? A
 * warning never stops anyone saving; it says what is over and what to do about it.
 */
export function CapacityNotice({ capacity }: { capacity: Capacity }) {
  const over = capacity.checks.filter(
    (check) => check.status === 'over' || check.status === 'no_capacity',
  )
  const unknown = capacity.checks.filter((check) => check.status === 'unknown')

  if (capacity.status === 'warning') {
    return (
      <Alert variant="warning" data-testid="capacity-warning">
        <TriangleAlertIcon aria-hidden="true" />
        <AlertTitle>This event may need more than our AI and design accounts can serve</AlertTitle>
        <AlertDescription>
          <p>If every team is full and uses its whole budget, this goes over capacity:</p>
          <ul className="list-disc pl-5">
            {over.map((check) => (
              <li key={`${check.service}-${check.measure}`}>{overLine(check)}</li>
            ))}
          </ul>
          {unknown.length > 0 && <p>{unknownLine(unknown)}</p>}
          <p>{basis(capacity)}</p>
          <p>
            You can still save and run it. To be safe, lower the team limit or the budgets, or ask a
            FaithTech admin to add capacity.
          </p>
        </AlertDescription>
      </Alert>
    )
  }
  if (capacity.status === 'unknown') {
    return (
      <Alert variant="info" data-testid="capacity-unknown">
        <InfoIcon aria-hidden="true" />
        <AlertTitle>We couldn't check capacity for everything</AlertTitle>
        <AlertDescription>
          <p>{unknownLine(unknown)} Ask a FaithTech admin to set it.</p>
        </AlertDescription>
      </Alert>
    )
  }
  return (
    <Alert variant="success" data-testid="capacity-ok">
      <CircleCheckIcon aria-hidden="true" />
      <AlertTitle>Capacity looks fine</AlertTitle>
      <AlertDescription>
        <p>Even with every team full, the expected load fits our AI and design accounts.</p>
        <p>{basis(capacity)}</p>
      </AlertDescription>
    </Alert>
  )
}

function overLine(check: CapacityCheck): string {
  const needed = `${check.label}: ${formatNumber(check.expected)} needed`
  if (check.status === 'no_capacity' || check.available === null) {
    return `${needed}, and there is no capacity for it.`
  }
  return `${needed}, ${formatNumber(check.available)} available (${formatNumber(
    check.percent ?? 0,
  )}%).`
}

/** How the numbers were worked out: the busiest hour, and events running at the same time. */
function basis(capacity: Capacity): string {
  const peak = `Hourly numbers assume the busiest hour is ${formatNumber(capacity.peak_factor)}× the average.`
  if (capacity.overlapping_events === 0) return peak
  const others =
    capacity.overlapping_events === 1
      ? '1 other event'
      : `${formatNumber(capacity.overlapping_events)} other events`
  return `${peak} They include ${others} whose AI access is open at the same time.`
}

function unknownLine(checks: CapacityCheck[]): string {
  return `Capacity isn't set for: ${checks.map((check) => check.label).join(', ')}.`
}

const STATUS_BADGE = {
  ok: { label: 'Fits', variant: 'success' },
  over: { label: 'Over', variant: 'warning' },
  no_capacity: { label: 'No capacity', variant: 'warning' },
  unknown: { label: 'Not set', variant: 'outline' },
} as const

/** Every check, for the event page. A list rather than a table, so it fits a phone. */
export function CapacityTable({ capacity }: { capacity: Capacity }) {
  if (capacity.checks.length === 0) {
    return <p className="text-muted-foreground">AI and design access are off for this event.</p>
  }
  return (
    <ul className="divide-y rounded-lg border" aria-label="Capacity checks">
      {capacity.checks.map((check) => {
        const badge = STATUS_BADGE[check.status]
        return (
          <li
            key={`${check.service}-${check.measure}`}
            className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 p-3 text-sm"
          >
            <span className="font-medium">{check.label}</span>
            <span className="flex flex-wrap items-center gap-3 text-sm">
              <span className="tabular-nums">
                {formatNumber(check.expected)} needed ·{' '}
                {check.available === null
                  ? 'capacity not set'
                  : `${formatNumber(check.available)} available`}
              </span>
              <Badge variant={badge.variant}>
                {badge.label}
                {check.percent !== null && check.status === 'over'
                  ? ` · ${formatNumber(check.percent)}%`
                  : ''}
              </Badge>
            </span>
          </li>
        )
      })}
    </ul>
  )
}
