/**
 * Strip what must never leave the browser in an error report: URL fragments (sign-in links
 * carry their token there), sensitive query parameters and email addresses. Applied to
 * every event and breadcrumb before the SDK sends it.
 */

const EMAIL = /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g
const SENSITIVE_PARAM = /(token|code|key|secret|password|session|auth|email|next)/i
const URL_IN_TEXT = /\bhttps?:\/\/[^\s"'<>]+|(?:^|(?<=\s))\/[^\s"'<>]*/g

export function scrubUrl(url: string): string {
  const hashless = url.split('#', 1)[0] ?? ''
  const [path, query] = hashless.split('?', 2) as [string, string | undefined]
  if (query === undefined) return path.replace(EMAIL, '[email]')
  const kept = query
    .split('&')
    .map((pair) => {
      const name = pair.split('=', 1)[0] ?? ''
      return SENSITIVE_PARAM.test(decodeURIComponent(name)) ? `${name}=[filtered]` : pair
    })
    .join('&')
  return `${path}?${kept}`.replace(EMAIL, '[email]')
}

export function scrubText(text: string): string {
  return text.replace(URL_IN_TEXT, (url) => scrubUrl(url)).replace(EMAIL, '[email]')
}

function scrubValue(value: unknown, depth = 0): unknown {
  if (typeof value === 'string') return scrubText(value)
  if (depth > 6 || value === null || typeof value !== 'object') return value
  if (Array.isArray(value)) return value.map((v) => scrubValue(v, depth + 1))
  const out: Record<string, unknown> = {}
  for (const [k, v] of Object.entries(value)) {
    out[k] =
      /^(url|from|to)$/.test(k) && typeof v === 'string' ? scrubUrl(v) : scrubValue(v, depth + 1)
  }
  return out
}

interface ScrubbableEvent {
  message?: string
  request?: { url?: string; query_string?: unknown; headers?: unknown; cookies?: unknown }
  exception?: { values?: { value?: string }[] }
  breadcrumbs?: ScrubbableBreadcrumb[]
  user?: unknown
  extra?: Record<string, unknown>
}

interface ScrubbableBreadcrumb {
  message?: string
  data?: Record<string, unknown>
}

export function scrubBreadcrumb<B extends ScrubbableBreadcrumb>(breadcrumb: B): B {
  if (breadcrumb.message) breadcrumb.message = scrubText(breadcrumb.message)
  if (breadcrumb.data) breadcrumb.data = scrubValue(breadcrumb.data) as Record<string, unknown>
  return breadcrumb
}

export function scrubEvent<E extends ScrubbableEvent>(event: E): E {
  if (event.message) event.message = scrubText(event.message)
  if (event.request) {
    if (event.request.url) event.request.url = scrubUrl(event.request.url)
    delete event.request.query_string
    delete event.request.cookies
    delete event.request.headers
  }
  for (const exception of event.exception?.values ?? []) {
    if (exception.value) exception.value = scrubText(exception.value)
  }
  event.breadcrumbs?.forEach(scrubBreadcrumb)
  delete event.user
  if (event.extra) event.extra = scrubValue(event.extra) as Record<string, unknown>
  return event
}
