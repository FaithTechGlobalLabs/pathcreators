import {
  ActivityIcon,
  BookOpenIcon,
  CircleUserIcon,
  LogOutIcon,
  MoonIcon,
  SunIcon,
} from 'lucide-react'
import { Link, useLocation } from 'react-router'

import { Button } from '../../components/ui/button'
import {
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
} from '../../components/ui/dropdown-menu'
import { isTheme } from '../../theme/theme'
import { GUIDE_URL } from '../guide'
import { useTheme } from '../../theme/useTheme'
import { SIGN_IN_PATH, signInPath } from './paths'
import { useSession, type SessionUser } from './session'
import type { useSignOut } from './sign-out'

/** "Sign in" for signed-out pages, coming back to this page afterwards. */
export function SignInButton({ className }: { className?: string }) {
  const session = useSession()
  const location = useLocation()
  if (session.isPending || session.data?.authenticated) return null
  if (location.pathname.startsWith(SIGN_IN_PATH)) return null
  return (
    <Button asChild size="sm" variant="outline" className={className}>
      <Link to={signInPath(location.pathname + location.search)}>Sign in</Link>
    </Button>
  )
}

/**
 * The account menu's items (inside the sidebar's account block): who you are, your account,
 * the system status for admins, the help guide, the theme, and sign out.
 */
export function AccountMenuItems({
  user,
  signOut,
  guideHref = GUIDE_URL,
}: {
  user: SessionUser
  /** From `useSignOut()` in the shell, which stays mounted while the menu closes. */
  signOut: ReturnType<typeof useSignOut>
  /** The user guide, at the tutorial for your role (`app/guide.ts`). */
  guideHref?: string
}) {
  const { theme, setTheme } = useTheme()
  return (
    <>
      <DropdownMenuLabel className="truncate">{user.email}</DropdownMenuLabel>
      <DropdownMenuItem asChild>
        <Link to="/account">
          <CircleUserIcon aria-hidden="true" />
          Account
        </Link>
      </DropdownMenuItem>
      {user.roles.includes('admin') && (
        <DropdownMenuItem asChild>
          <Link to="/status">
            <ActivityIcon aria-hidden="true" />
            System status
          </Link>
        </DropdownMenuItem>
      )}
      <DropdownMenuItem asChild>
        <a href={guideHref}>
          <BookOpenIcon aria-hidden="true" />
          Help guide
        </a>
      </DropdownMenuItem>
      <DropdownMenuSeparator />
      <DropdownMenuLabel>Theme</DropdownMenuLabel>
      <DropdownMenuRadioGroup
        value={theme}
        onValueChange={(value) => {
          if (isTheme(value)) setTheme(value)
        }}
      >
        <DropdownMenuRadioItem
          value="dark"
          onSelect={(event) => {
            event.preventDefault()
          }}
        >
          <MoonIcon aria-hidden="true" />
          Dark
        </DropdownMenuRadioItem>
        <DropdownMenuRadioItem
          value="light"
          onSelect={(event) => {
            event.preventDefault()
          }}
        >
          <SunIcon aria-hidden="true" />
          Light
        </DropdownMenuRadioItem>
      </DropdownMenuRadioGroup>
      <DropdownMenuSeparator />
      <DropdownMenuItem
        disabled={signOut.isPending}
        onSelect={() => {
          signOut.mutate()
        }}
      >
        <LogOutIcon aria-hidden="true" />
        {signOut.isPending ? 'Signing out…' : 'Sign out'}
      </DropdownMenuItem>
    </>
  )
}
