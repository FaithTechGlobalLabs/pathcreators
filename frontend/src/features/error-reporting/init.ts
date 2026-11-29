/**
 * Browser error reporting (Sentry), off unless the API says it is on.
 *
 * The API decides: `GET /api/observability/client-config` answers `enabled: false` when the
 * `sentry_dsn` secret is absent. When on, the SDK is loaded lazily (no cost when off) and
 * sends to the API's same-origin tunnel, which forwards to our Sentry project. The browser
 * never sees the real DSN. No user data, no session replay, no cookies or bodies.
 */

import { scrubBreadcrumb, scrubEvent } from './scrub'

export const CLIENT_CONFIG_URL = '/api/observability/client-config'

export interface SentryClientConfig {
  enabled: boolean
  dsn?: string
  tunnel?: string
  environment?: string
  release?: string
}

interface ClientConfigResponse {
  sentry?: SentryClientConfig
}

type SentryModule = Pick<typeof import('@sentry/browser'), 'init'>

export interface InitDeps {
  fetchFn?: typeof fetch
  loadSentry?: () => Promise<SentryModule>
}

let started: Promise<boolean> | undefined

async function readConfig(fetchFn: typeof fetch): Promise<SentryClientConfig | undefined> {
  try {
    const response = await fetchFn(CLIENT_CONFIG_URL, { headers: { Accept: 'application/json' } })
    if (!response.ok) return undefined
    const body = (await response.json()) as ClientConfigResponse
    return body.sentry
  } catch {
    return undefined
  }
}

/** Start error reporting once. Resolves to whether it is on. Never throws. */
export function initErrorReporting(deps: InitDeps = {}): Promise<boolean> {
  started ??= (async () => {
    const config = await readConfig(deps.fetchFn ?? fetch)
    if (!config?.enabled || !config.dsn || !config.tunnel) return false
    try {
      const Sentry = await (deps.loadSentry ?? (() => import('@sentry/browser')))()
      Sentry.init({
        dsn: config.dsn,
        tunnel: config.tunnel,
        environment: config.environment,
        release: config.release,
        // No user identity, cookies or bodies; sensitive-looking query params are filtered.
        dataCollection: { userInfo: false, cookies: false, httpBodies: [] },
        // Errors only: no performance tracing, no session replay.
        tracesSampleRate: 0,
        // Sign-in links carry tokens in the fragment; never send them, or any email address.
        beforeSend: (event) => scrubEvent(event),
        beforeBreadcrumb: (breadcrumb) => scrubBreadcrumb(breadcrumb),
      })
      return true
    } catch {
      return false
    }
  })()
  return started
}

/** Tests only. */
export function resetErrorReportingForTests(): void {
  started = undefined
}
