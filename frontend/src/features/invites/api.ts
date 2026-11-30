import type { QueryClient } from '@tanstack/react-query'

import type { Schemas } from '../../api/client'
import { ApiError, sendJson } from '../../app/auth/session'
import type { SignedIn } from '../auth/api'

/** What an invite link is for: `setup` (a new account) or `reset` (a new password). */
export type InvitePreview = Schemas['InviteLinkPreviewOut']

export function previewInvite(client: QueryClient, token: string) {
  return sendJson<InvitePreview>(client, 'POST', '/api/auth/invite/preview', { token })
}

export interface AcceptInput {
  token: string
  name: string | null
  email: string | null
  password: string
}

export function acceptInvite(client: QueryClient, input: AcceptInput) {
  return sendJson<SignedIn>(client, 'POST', '/api/auth/invite/accept', input, {
    newSession: true,
  })
}

/** Read `#token=…` once and take it out of the address bar and the history. */
let taken: { hash: string; token: string | null } | null = null
export function takeTokenFromUrl(): string | null {
  const hash = window.location.hash
  if (!hash && taken) return taken.token // StrictMode runs initialisers twice
  const params = new URLSearchParams(hash.replace(/^#/, ''))
  const token = params.get('token')
  if (hash) {
    window.history.replaceState(
      window.history.state,
      '',
      window.location.pathname + window.location.search,
    )
  }
  const valid = token && /^[A-Za-z0-9_-]{16,128}$/.test(token) ? token : null
  taken = { hash, token: valid }
  return valid
}

/** For tests: forget the token read on an earlier page load. */
export function forgetTakenToken() {
  taken = null
}

export interface PasswordRules {
  min: number
  max: number
}

/**
 * The checks the browser can make before sending (the API makes them again, plus the
 * common-password list): length, not the email address, and the two copies match.
 */
export function passwordProblem(
  password: string,
  email: string | null,
  rules: PasswordRules,
): string | null {
  const value = password.normalize('NFKC')
  // Characters as the API counts them (code points, not UTF-16 units).
  const length = value.replace(/[\uD800-\uDBFF][\uDC00-\uDFFF]/g, '_').length
  if (!value) return 'Choose a password.'
  if (length < rules.min) {
    return `Use at least ${String(rules.min)} characters. A few words you'll remember work well.`
  }
  if (length > rules.max) return `Use ${String(rules.max)} characters or fewer.`
  const address = email?.trim().toLowerCase()
  if (address && [address, address.split('@')[0]].includes(value.toLowerCase())) {
    return "Don't use your email address as your password."
  }
  return null
}

export function confirmProblem(password: string, confirm: string): string | null {
  if (!confirm) return 'Type the password again.'
  return confirm === password ? null : "The two passwords don't match."
}

const MESSAGES: Record<string, string> = {
  invalid_invite:
    "This link doesn't work any more. It may have been used already, or it expired. Ask the person who sent it for a new one.",
  account_exists:
    "There's already an account for this address. Sign in instead, or ask your organiser for a password reset link.",
  account_disabled: 'This account has been turned off. Ask a FaithTech admin for help.',
  rate_limited: 'Too many tries from this network. Wait a few minutes, then try again.',
  try_again_shortly: 'Sign-in is busy right now. Try again in a minute.',
}

/** Plain words for whatever went wrong (voice guide §4). Field problems use `fields`. */
export function inviteErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return (
      MESSAGES[error.code] ??
      (error.status === 422
        ? error.message
        : "This didn't work, and it's on our side. Try again in a minute.")
    )
  }
  return "We couldn't reach PathCreators. Check your internet connection, then try again."
}
