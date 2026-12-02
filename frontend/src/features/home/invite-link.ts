/** The pages an invite or sign-in email links to. Anything else is not an invite link. */
const INVITE_PATHS = ['/invite', '/join', '/sign-in/link']

/**
 * Where a pasted invite link goes, as a path on this site (with its query and `#token=…`), or
 * null when it isn't one of our invite links. Only this site's own addresses are followed.
 */
export function inviteDestination(value: string, origin = window.location.origin): string | null {
  const text = value.trim()
  if (!text) return null
  let url: URL
  try {
    url = new URL(text, origin)
  } catch {
    return null
  }
  if (url.origin !== origin) return null
  const path = url.pathname.replace(/\/+$/, '')
  if (!INVITE_PATHS.includes(path)) return null
  return `${path}${url.search}${url.hash}`
}
