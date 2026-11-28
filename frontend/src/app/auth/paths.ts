export const SIGN_IN_PATH = '/sign-in'

/** Keep `next` only if it is a page on this site, so sign-in can never send people elsewhere. */
export function safeNext(value: string | null | undefined): string | null {
  if (!value?.startsWith('/') || value.startsWith('//') || value.includes('\\')) return null
  if (value.startsWith(SIGN_IN_PATH)) return null
  for (const ch of value) {
    const code = ch.charCodeAt(0)
    if (code < 0x20 || code === 0x7f) return null
  }
  return value
}

/** `/sign-in?next=<where you were>`, so sign-in brings you back. */
export function signInPath(next?: string | null): string {
  const safe = safeNext(next)
  return safe ? `${SIGN_IN_PATH}?next=${encodeURIComponent(safe)}` : SIGN_IN_PATH
}
