import type { QueryClient } from '@tanstack/react-query'

import type { Schemas } from '../../api/client'
import { ApiError, sendJson, type SessionUser } from '../../app/auth/session'

/** A new session (sign-in clears every cached answer first: `startNewSession`), plus `next` (where the person was going, checked by the API) and
 * `switched_from` (a different account this browser was signed in to just before). */
export type SignedIn = Schemas['SignedInOut']

/** Router state that makes the shell show "you switched accounts" (see AppLayout), and the
 * account page say an invite's password was removed (`passwordRemoved`, X-8 reclaim). */
export function afterSignIn(result: SignedIn) {
  const state = {
    ...(result.switched_from && result.user
      ? { accountSwitch: { from: result.switched_from, to: result.user.display_name } }
      : {}),
    ...(result.password_removed ? { passwordRemoved: true } : {}),
  }
  return Object.keys(state).length ? state : undefined
}

/**
 * Where to go after signing in: the page asked for, unless this sign-in took back an account
 * someone had set up with this address from an invite link. Then the account page, which
 * says what changed.
 */
export function landingAfterSignIn(result: SignedIn, wanted: string | null): string {
  return result.password_removed ? '/account' : (wanted ?? '/')
}

export function previewLink(client: QueryClient, token: string) {
  return sendJson<Schemas['LinkPreviewOut']>(client, 'POST', '/api/auth/sign-in/link/preview', {
    token,
  })
}

export function startSignIn(client: QueryClient, email: string, next: string | null) {
  return sendJson<Schemas['StartOut']>(client, 'POST', '/api/auth/sign-in', {
    email,
    next,
  })
}

export function signInWithCode(client: QueryClient, email: string, code: string) {
  return sendJson<SignedIn>(
    client,
    'POST',
    '/api/auth/sign-in/code',
    { email, code },
    { newSession: true },
  )
}

export function signInWithLink(client: QueryClient, token: string) {
  return sendJson<SignedIn>(
    client,
    'POST',
    '/api/auth/sign-in/link',
    { token },
    { newSession: true },
  )
}

/** Email and password (X-8): for people who set one up from an invite link. */
export function signInWithPassword(
  client: QueryClient,
  email: string,
  password: string,
  next: string | null,
) {
  return sendJson<SignedIn>(
    client,
    'POST',
    '/api/auth/sign-in/password',
    { email, password, next },
    { newSession: true },
  )
}

export function devSignIn(client: QueryClient, email: string) {
  return sendJson<SignedIn>(client, 'POST', '/api/auth/dev-login', { email }, { newSession: true })
}

export function updateName(client: QueryClient, displayName: string) {
  return sendJson<SessionUser>(client, 'PATCH', '/api/auth/me', { display_name: displayName })
}

const MESSAGES: Record<string, string> = {
  invalid_email: "That doesn't look like an email address. Check it and try again.",
  rate_limited: 'Too many tries from this network. Wait a few minutes, then try again.',
  invalid_code:
    "That code didn't work. Check it, or send a new email. Codes work once, for 15 minutes.",
  too_many_attempts:
    'Too many codes were tried for this address. Open the link in the email instead, or try again in an hour.',
  try_again_shortly: 'Sign-in is busy right now. Try again in a minute.',
  invalid_link: 'This sign-in link has expired or was already used.',
  account_disabled: 'This account has been turned off. Ask a FaithTech admin for help.',
  invalid_name: 'Add a name of 100 characters or fewer.',
}

/** Plain words for whatever went wrong (voice guide §4). */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return MESSAGES[error.code] ?? "This didn't work, and it's on our side. Try again in a minute."
  }
  return "We couldn't reach PathCreators. Check your internet connection, then try again."
}

export function errorCode(error: unknown): string | null {
  return error instanceof ApiError ? error.code : null
}

export const CODE_PATTERN = /^\d{6}$/

/** People paste codes with spaces or dashes; keep the digits. */
export function cleanCode(raw: string): string {
  return raw.replace(/[\s-]/g, '')
}
