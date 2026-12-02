import type { QueryClient } from '@tanstack/react-query'

import type { Schemas } from '../../api/client'
import { ApiError, fieldMessages } from '../../app/auth/session'

/**
 * The AI gateway admin screens (E12.S4) read and change four APIs, all admins only:
 * upstreams (`/api/admin/routing`), keys (`/api/admin/credentials`, write-only), prices and
 * capacity (`/api/admin/ai-gateway`). Every change is audited by the API.
 */
export type Upstream = Schemas['UpstreamOut']
export type UpstreamIn = Schemas['UpstreamIn']
export type UpstreamPatch = Schemas['UpstreamPatch']
export type Credential = Schemas['CredentialOut']
export type Price = Schemas['PriceOut']
export type PriceIn = Schemas['PriceIn']
export type Capacity = Schemas['PoolCapacityOut']
export type CapacityFigures = Schemas['CapacityFiguresOut']
export type Change = Schemas['AuditEntryOut']

export const ROUTING = '/api/admin/routing'
export const CREDENTIALS = '/api/admin/credentials'
export const ADMIN = '/api/admin/ai-gateway'

export const KEYS = {
  upstreams: ['admin', 'routing', 'upstreams'] as const,
  credentials: ['admin', 'credentials'] as const,
  prices: ['admin', 'ai-gateway', 'prices'] as const,
  capacity: ['admin', 'ai-gateway', 'capacity'] as const,
  changes: ['admin', 'ai-gateway', 'changes'] as const,
}

/** After any change: everything on these screens may show it (capacity, the change log...). */
export async function refreshAll(client: QueryClient) {
  await Promise.all([
    client.invalidateQueries({ queryKey: ['admin', 'routing'] }),
    client.invalidateQueries({ queryKey: KEYS.credentials }),
    client.invalidateQueries({ queryKey: ['admin', 'ai-gateway'] }),
  ])
}

export const quiet = { updateSession: false } as const

export async function getJson<T>(url: string): Promise<T> {
  const response = await fetch(url, {
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) {
    let code = `http_${String(response.status)}`
    let message = ''
    let fields: Record<string, string> = {}
    try {
      const body = (await response.json()) as {
        detail?: { code?: string; message?: string; fields?: unknown }
      }
      code = body.detail?.code ?? code
      message = body.detail?.message ?? ''
      fields = fieldMessages(body.detail?.fields)
    } catch {
      // Not JSON: keep the status.
    }
    throw new ApiError(response.status, code, message, fields)
  }
  return (await response.json()) as T
}

const MESSAGES: Record<string, string> = {
  forbidden: 'Only FaithTech admins can change the AI gateway.',
  not_signed_in: 'Your session has ended. Sign in again, then try once more.',
  credential_store_unavailable:
    "Keys can't be stored on this server yet: its master key is missing. Ask the platform team.",
  credential_name_taken:
    'A key with this name already exists. Rotate it instead, or pick a new name.',
  upstream_name_taken: 'An upstream with this name already exists. Pick another name.',
  upstream_in_use: 'This upstream is still in use. Disable it instead.',
}

/** Plain words for an API error. The API's own messages are already written for people. */
export function messageFor(error: unknown): string {
  if (error instanceof ApiError) {
    return MESSAGES[error.code] ?? (error.message || "This didn't work. Try again in a minute.")
  }
  return "We couldn't reach PathCreators. Check your internet connection, then try again."
}

export const TYPE_LABELS: Record<string, string> = {
  anthropic_api: 'Anthropic API key',
  cloud_claude: 'Claude through a cloud provider',
  other_provider: 'Another AI provider (translated)',
}

/** Which kind of stored key each kind of upstream signs in with. */
export const CREDENTIAL_KIND: Record<string, string> = {
  anthropic_api: 'anthropic_api_key',
  cloud_claude: 'cloud_credential',
  other_provider: 'provider_api_key',
}

export const KIND_LABELS: Record<string, string> = {
  anthropic_api_key: 'Anthropic API key (pool)',
  cloud_credential: 'Claude through a cloud provider',
  provider_api_key: 'Another AI provider',
  mobbin_api_key: 'Mobbin (design inspiration)',
  other: 'Other',
}

export function healthLabel(upstream: Pick<Upstream, 'enabled'> & { state?: string | null }): {
  text: string
  variant: 'success' | 'warning' | 'destructive' | 'secondary'
} {
  if (!upstream.enabled) return { text: 'Disabled', variant: 'secondary' }
  if (upstream.state === 'open') return { text: 'Failing, cooling down', variant: 'destructive' }
  if (upstream.state === 'half-open') return { text: 'Recovering', variant: 'warning' }
  if (upstream.state === 'closed') return { text: 'Healthy', variant: 'success' }
  // Nothing served or failed yet: not "Healthy" before any traffic (#41).
  return { text: 'Not checked yet', variant: 'secondary' }
}

export function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

export function formatNumber(value: number | null | undefined): string {
  return value === null || value === undefined ? 'not set' : value.toLocaleString()
}

/** "3.000000" → "$3.00"; "0.125000" → "$0.125". Prices are US dollars per million tokens. */
export function usd(value: string): string {
  const amount = Number(value)
  if (!Number.isFinite(amount)) return value
  const exact = Number(amount.toFixed(6))
  return Math.round(exact * 100) === exact * 100 ? `$${exact.toFixed(2)}` : `$${String(exact)}`
}

/** Comma-separated text → a clean list ("claude-*, claude-haiku-*" → two patterns). */
export function splitList(value: string): string[] {
  return value
    .split(',')
    .map((v) => v.trim())
    .filter(Boolean)
}

/** A `datetime-local` value (local time, no zone) → ISO with the browser's offset. */
export function localToIso(value: string): string | null {
  if (!value) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date.toISOString()
}

/** Field errors the form has no field for: shown above the form, so none is ever lost. */
export function otherFieldErrors(
  fields: Readonly<Record<string, string>>,
  shown: readonly string[],
): string[] {
  return Object.entries(fields)
    .filter(([field]) => !shown.includes(field))
    .map(([, message]) => message)
}

/** The upstream's health as a status pill (`LiveStatus`). */
export function healthStatus(
  upstream: Pick<Upstream, 'enabled'> & { state?: string | null },
): 'success' | 'failed' | 'warning' | 'idle' | 'pending' {
  if (!upstream.enabled) return 'idle'
  if (upstream.state === 'open') return 'failed'
  if (upstream.state === 'half-open') return 'warning'
  if (upstream.state === 'closed') return 'success'
  return 'pending'
}
