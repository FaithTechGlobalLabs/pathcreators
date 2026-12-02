import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router'

import { toast } from '../../components/ui/toast'
import { SIGN_IN_PATH } from './paths'
import { clearUntilSignOut, sendJson, startNewSession, type SessionState } from './session'

/** Sign out: tell the API, forget this account's data, and go to sign-in with a note. */
export function useSignOut() {
  const client = useQueryClient()
  const navigate = useNavigate()
  return useMutation({
    mutationFn: () =>
      sendJson<SessionState>(client, 'POST', '/api/auth/sign-out', undefined, {
        updateSession: false,
      }),
    onSuccess: async (signedOut) => {
      clearUntilSignOut()
      // Leave the page first: a guarded page would otherwise send you to sign in by itself,
      // without the "You've signed out" note.
      await navigate(SIGN_IN_PATH, { state: { signedOut: true } })
      // Nothing cached for the account that just left may stay in memory.
      startNewSession(client, signedOut)
    },
    onError: () => {
      toast.error("We couldn't sign you out. Try again.")
    },
  })
}
