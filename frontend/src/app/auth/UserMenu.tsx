import { useMutation, useQueryClient } from '@tanstack/react-query'
import { LogOutIcon, UserRoundIcon } from 'lucide-react'
import { Link, useLocation, useNavigate } from 'react-router'

import { cn } from '../../components/cn'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { focusRing } from '../../components/ui/styles'
import { SIGN_IN_PATH, signInPath } from './paths'
import { primaryRole, roleLabel } from './roles'
import {
  clearUntilSignOut,
  sendJson,
  startNewSession,
  useSession,
  type SessionState,
} from './session'

/** Header corner: who is signed in, with their role and a way to sign out; or a sign-in link. */
export function UserMenu({ onNavigate }: { onNavigate?: () => void }) {
  const session = useSession()
  const client = useQueryClient()
  const navigate = useNavigate()
  const location = useLocation()
  const signOut = useMutation({
    mutationFn: () =>
      sendJson<SessionState>(client, 'POST', '/api/auth/sign-out', undefined, {
        updateSession: false,
      }),
    onSuccess: async (signedOut) => {
      clearUntilSignOut()
      onNavigate?.()
      // Leave the page first: a guarded page would otherwise send you to sign in by itself,
      // without the "You've signed out" note.
      await navigate(SIGN_IN_PATH, { state: { signedOut: true } })
      // Nothing cached for the account that just left may stay in memory.
      startNewSession(client, signedOut)
    },
  })

  if (session.isPending) return null
  const user = session.data?.user
  if (!user) {
    if (location.pathname.startsWith(SIGN_IN_PATH)) return null
    return (
      <Button asChild variant="outline" size="sm">
        <Link to={signInPath(location.pathname + location.search)} onClick={onNavigate}>
          Sign in
        </Link>
      </Button>
    )
  }

  const role = roleLabel(primaryRole(user))
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Link
        to="/account"
        onClick={onNavigate}
        className={cn(
          'inline-flex min-h-10 items-center gap-2 rounded-md px-2 text-sm hover:bg-muted',
          focusRing,
        )}
        data-testid="current-user"
      >
        <UserRoundIcon className="size-4 text-muted-foreground" aria-hidden="true" />
        <span className="font-medium">{user.display_name}</span>
        <Badge variant="secondary">{role}</Badge>
      </Link>
      <Button
        variant="ghost"
        size="sm"
        onClick={() => {
          signOut.mutate()
        }}
        disabled={signOut.isPending}
      >
        <LogOutIcon aria-hidden="true" />
        {signOut.isPending ? 'Signing out…' : 'Sign out'}
      </Button>
      {signOut.isError && (
        <p role="alert" className="w-full text-sm text-destructive">
          We couldn't sign you out. Try again.
        </p>
      )}
    </div>
  )
}
