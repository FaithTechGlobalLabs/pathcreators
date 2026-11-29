import type { SessionUser } from '../../app/auth/session'
import { cn } from '../../components/cn'
import { focusRing } from '../../components/ui/styles'

/** Admins and event managers for every event may create events (the API checks too). */
export function canCreateEvents(user: SessionUser | null): boolean {
  return Boolean(user && (user.roles.includes('admin') || user.roles.includes('event-manager')))
}

/** FaithTech admins (the API checks too). */
export function isAdmin(user: SessionUser | null): boolean {
  return Boolean(user?.roles.includes('admin'))
}

export const linkClass = cn('rounded-sm text-link underline underline-offset-4', focusRing)
