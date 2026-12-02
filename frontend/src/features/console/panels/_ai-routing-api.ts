import type { Schemas } from '../../../api/client'
import { ApiError, fieldMessages } from '../../../app/auth/session'

/** Routing policies and usage per upstream (E06.S7, GW-13). Upstreams themselves are managed
 * in AI gateway settings (`features/ai-gateway`, E12.S4). */
export type Upstream = Schemas['UpstreamOut']
export type UpstreamIn = Schemas['UpstreamIn']
export type Policy = Schemas['PolicyOut']
export type PolicyIn = Schemas['PolicyIn']
export type RoutingUsage = Schemas['EventRoutingUsageOut']

export const BASE = '/api/admin/routing'
export const USAGE_POLL_MS = 15_000

export function policyKey(eventId: string) {
  return ['admin', 'routing', 'policy', eventId] as const
}

export function usageKey(eventId: string) {
  return ['admin', 'routing', 'usage', eventId] as const
}

export const TYPE_LABELS: Record<string, string> = {
  anthropic_api: 'Anthropic API key',
  cloud_claude: 'Claude through a cloud provider',
  other_provider: 'Another AI provider (translated)',
}

export async function getJson<T>(url: string): Promise<T> {
  const response = await fetch(url, {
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
  return (await response.json()) as T
}

const MESSAGES: Record<string, string> = {
  forbidden: 'Only FaithTech admins can change AI routing.',
  not_signed_in: 'Your session has ended. Sign in again, then try once more.',
}

/** Plain words for an API error. The API's own message is already written for people. */
export function messageFor(error: unknown): string {
  if (error instanceof ApiError) {
    return MESSAGES[error.code] ?? (error.message || "This didn't work. Try again in a minute.")
  }
  return "We couldn't reach PathCreators. Check your internet connection, then try again."
}

/** "key-a:5xx" → "key-a failed (5xx)"; "key-b:ok" → "key-b". */
export function describeAttempt(attempt: string): string {
  const [name, reason] = attempt.split(':', 2)
  if (!reason || reason === 'ok') return name ?? attempt
  return `${name ?? ''} failed (${reason.replace(/_/g, ' ')})`
}

/** Tier choice per upstream → the policy's tier lists (primary first, empty tiers dropped). */
export function tiersFrom(choice: Record<string, number>): string[][] {
  const tiers: string[][] = []
  for (const [name, tier] of Object.entries(choice)) {
    if (tier < 1) continue
    while (tiers.length < tier) tiers.push([])
    tiers[tier - 1]?.push(name)
  }
  return tiers.filter((t) => t.length > 0).map((t) => [...t].sort())
}

/**
 * Each upstream's role as the form starts. With the default routing (no policy of its own) that
 * is what actually serves: each upstream at its own tier, so the roles agree with "Serves this
 * event?" (#40).
 */
export function choiceFrom(policy: Policy): Record<string, number> {
  const choice: Record<string, number> = {}
  if (!policy.custom) {
    for (const status of policy.effective) {
      if (status.serves && status.tier !== null) choice[status.upstream] = status.tier
    }
    return choice
  }
  policy.tiers.forEach((tier, i) => {
    for (const name of tier) choice[name] = i + 1
  })
  return choice
}
