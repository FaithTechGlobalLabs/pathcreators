import { useQuery } from '@tanstack/react-query'

import type { Schemas } from '../../api/client'
import { ApiError, fieldMessages } from '../../app/auth/session'

/**
 * What teams cost (E13.S3, COST-01/COST-03). Every event carries `spend`: one team's fixed costs
 * for the AI access window and the AI budget the cap leaves. The console's breakdown
 * (`/api/spend/events/{id}`) adds each approved team: AI so far (actual), and hosting, database
 * and CI (estimates for the whole window).
 */
export type SpendSummary = Schemas['EventSpendSummaryOut']
export type EventSpend = Schemas['EventSpendOut']
export type TeamSpend = Schemas['TeamSpendOut']
export type SpendPrice = Schemas['SpendPriceOut']

export function eventSpendQueryKey(id: string) {
  return ['events', id, 'spend'] as const
}

const dollars = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})

/** `$1,234.56`. Costs are rounded up to the cent, so an estimate never reads lower than it is. */
export function money(value: number): string {
  return dollars.format(Math.ceil(Math.round(value * 10_000) / 100) / 100)
}

/** A budget, rounded down to the cent, so it never reads higher than it is. */
export function budget(value: number): string {
  return dollars.format(Math.floor(Math.round(value * 10_000) / 100) / 100)
}

/** `19 days`, `1 day` (rounded up). */
export function days(hoursValue: number): string {
  const n = Math.max(1, Math.ceil(hoursValue / 24 - 1e-9))
  return `${String(n)} ${n === 1 ? 'day' : 'days'}`
}

/** `46 hours`, `5.5 hours`, `1 hour`. */
export function hours(value: number): string {
  const shown = Number.isInteger(value) ? String(value) : value.toFixed(1)
  return `${shown} ${value === 1 ? 'hour' : 'hours'}`
}

export function spendErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 403) return 'Only the managers of this event can see what it costs.'
    if (error.status === 404) return "We can't find that event."
    return error.message
  }
  return 'We could not load what this event costs. Check your connection and try again.'
}

async function getSpend(id: string): Promise<EventSpend> {
  const response = await fetch(`/api/spend/events/${encodeURIComponent(id)}`, {
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) {
    let code = `http_${String(response.status)}`
    let message = `Request failed with status ${String(response.status)}`
    let fields: Record<string, string> = {}
    try {
      const body = (await response.json()) as {
        detail?: { code?: string; message?: string; fields?: unknown }
      }
      code = body.detail?.code ?? code
      message = body.detail?.message ?? message
      fields = fieldMessages(body.detail?.fields)
    } catch {
      // Not JSON: keep the status.
    }
    throw new ApiError(response.status, code, message, fields)
  }
  return (await response.json()) as EventSpend
}

/** The event's spend breakdown, refreshed every five minutes while the console is open. */
export function useEventSpend(id: string) {
  return useQuery({
    queryKey: eventSpendQueryKey(id),
    queryFn: () => getSpend(id),
    refetchInterval: 5 * 60_000,
  })
}
