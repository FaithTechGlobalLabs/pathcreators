import type { QueryClient } from '@tanstack/react-query'

import type { Schemas } from '../../api/client'
import { ApiError, sendJson } from '../../app/auth/session'

/** Can the account be deleted now, and if not, what to do first (`GET /api/privacy/me/deletion`). */
export type DeletionCheck = Schemas['DeletionCheckOut']
export type Blocker = Schemas['BlockerOut']

export const DELETION_CHECK_KEY = ['privacy', 'deletion-check'] as const

export async function fetchDeletionCheck(): Promise<DeletionCheck> {
  const response = await fetch('/api/privacy/me/deletion', {
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) throw new ApiError(response.status, `http_${response.status}`, 'check failed')
  return (await response.json()) as DeletionCheck
}

/** Everything PathCreators holds about you, as the JSON document the API sends. */
export function exportMyData(client: QueryClient) {
  return sendJson<Record<string, unknown>>(client, 'POST', '/api/privacy/me/export', undefined, {
    updateSession: false,
  })
}

/** How long the file's object URL lives after the download starts (some browsers read it late). */
export const REVOKE_AFTER_MS = 30_000

/** Save the export as a file in the browser's downloads. */
export function saveAsFile(data: unknown, filename = 'pathcreators-my-data.json') {
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.append(link)
  link.click()
  link.remove()
  setTimeout(() => {
    URL.revokeObjectURL(url)
  }, REVOKE_AFTER_MS)
}

/** Email a fresh 6-digit code to the account's address, to confirm the deletion. */
export function sendDeletionCode(client: QueryClient) {
  return sendJson<Schemas['CodeSentOut']>(
    client,
    'POST',
    '/api/privacy/me/deletion/code',
    undefined,
    {
      updateSession: false,
    },
  )
}

export function deleteMyAccount(client: QueryClient, code: string) {
  return sendJson<Schemas['DeletedOut']>(
    client,
    'POST',
    '/api/privacy/me/deletion',
    { code },
    { updateSession: false },
  )
}

const MESSAGES: Record<string, string> = {
  invalid_code:
    "That code didn't work. Check it, or send a new email. Codes work once, for 15 minutes.",
  too_many_attempts: 'Too many codes were tried. Try again in an hour.',
  rate_limited: 'Too many tries. Wait a few minutes, then try again.',
  too_many_exports: 'You can download your data 3 times an hour. Try again later.',
  not_signed_in: 'Your session has ended. Sign in again, then try again.',
}

/** Plain words for whatever went wrong. A refused deletion carries its own message. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === 'deletion_blocked') return error.message
    return MESSAGES[error.code] ?? "This didn't work, and it's on our side. Try again in a minute."
  }
  return "We couldn't reach PathCreators. Check your internet connection, then try again."
}
