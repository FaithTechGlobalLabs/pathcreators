import type { Schemas } from '../../../api/client'
import { ApiError, fieldMessages } from '../../../app/auth/session'

/** Upstreams, routing policies and usage per upstream (E06.S7, GW-12 … GW-15). */
export type Upstream = Schemas['UpstreamOut']
export type UpstreamIn = Schemas['UpstreamIn']
export type Policy = Schemas['PolicyOut']
export type PolicyIn = Schemas['PolicyIn']
export type RoutingUsage = Schemas['EventRoutingUsageOut']
export type Credential = Schemas['CredentialOut']

export const BASE = '/api/admin/routing'
export const UPSTREAMS_KEY = ['admin', 'routing', 'upstreams'] as const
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

export const CREDENTIAL_KIND: Record<string, string> = {
  anthropic_api: 'anthropic_api_key',
  cloud_claude: 'cloud_credential',
  other_provider: 'provider_api_key',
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
  upstream_name_taken: 'An upstream with this name already exists. Pick another name.',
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

export function healthLabel(upstream: Upstream): {
  text: string
  variant: 'success' | 'warning' | 'destructive' | 'secondary'
} {
  if (!upstream.enabled) return { text: 'Disabled', variant: 'secondary' }
  const state = upstream.health?.state
  if (state === 'open') return { text: 'Failing, cooling down', variant: 'destructive' }
  if (state === 'half-open') return { text: 'Recovering', variant: 'warning' }
  if (state === 'closed') return { text: 'Healthy', variant: 'success' }
  return { text: 'No data yet', variant: 'secondary' }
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

export function choiceFrom(policy: Policy): Record<string, number> {
  const choice: Record<string, number> = {}
  policy.tiers.forEach((tier, i) => {
    for (const name of tier) choice[name] = i + 1
  })
  return choice
}
