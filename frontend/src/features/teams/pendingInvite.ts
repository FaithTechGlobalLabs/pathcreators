import { UNTIL_SIGN_OUT_PREFIX } from '../../app/auth/session'

/**
 * Where a pending invite waits while its person signs in. The token never goes into a URL
 * (`next` is plain `/join`) or the sign-in record; it stays in this browser until it is used,
 * dismissed, refused for good (expired, registration closed, already on a team), it expires,
 * or the person signs out (the key carries the shell's sign-out prefix).
 *
 * It is kept for at most 24 hours, and never past the invite's own expiry once we know it.
 */
export const PENDING_INVITE_KEY = `${UNTIL_SIGN_OUT_PREFIX}pending-invite`
export const MAX_KEEP_MS = 24 * 60 * 60 * 1000

interface Stored {
  token: string
  expiresAt: number
}

function parse(raw: string | null): Stored | null {
  if (!raw) return null
  try {
    const value = JSON.parse(raw) as Partial<Stored>
    if (typeof value.token === 'string' && typeof value.expiresAt === 'number') {
      return { token: value.token, expiresAt: value.expiresAt }
    }
  } catch {
    // Not ours, or an older format: forget it.
  }
  return null
}

export function readPendingInvite(now = Date.now()): string | null {
  try {
    const stored = parse(localStorage.getItem(PENDING_INVITE_KEY))
    if (stored && stored.expiresAt > now) return stored.token
    localStorage.removeItem(PENDING_INVITE_KEY)
  } catch {
    // Storage blocked.
  }
  return null
}

/**
 * Keep `token` until `expiresAt` (the invite's own expiry, if known) or 24 hours from now,
 * whichever is sooner. With `onlyIfKept`, only shorten the expiry of a token already kept, so
 * a dismissed invite is never brought back.
 */
export function savePendingInvite(
  token: string,
  {
    expiresAt,
    onlyIfKept = false,
    now = Date.now(),
  }: {
    expiresAt?: string
    onlyIfKept?: boolean
    now?: number
  } = {},
) {
  try {
    const current = parse(localStorage.getItem(PENDING_INVITE_KEY))
    if (onlyIfKept && current?.token !== token) return
    const limits = [now + MAX_KEEP_MS]
    const own = expiresAt ? Date.parse(expiresAt) : NaN
    if (Number.isFinite(own)) limits.push(own)
    if (onlyIfKept && current) limits.push(current.expiresAt)
    const stored: Stored = { token, expiresAt: Math.min(...limits) }
    localStorage.setItem(PENDING_INVITE_KEY, JSON.stringify(stored))
  } catch {
    // Storage blocked: the invite still works in this tab, just not across sign-in.
  }
}

export function clearPendingInvite() {
  try {
    localStorage.removeItem(PENDING_INVITE_KEY)
  } catch {
    // Nothing stored.
  }
}

/** API answers after which the invite can never work for this person: forget it. */
export const FINAL_INVITE_ERRORS: ReadonlySet<string> = new Set([
  'invite_invalid',
  'registration_closed',
  'already_on_team',
  'team_withdrawn',
])
