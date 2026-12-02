import type { SessionUser } from '../../app/auth/session'
import { cn } from '../../components/cn'
import { focusRing } from '../../components/ui/styles'
import type { EventItem } from './api'

/** Admins and event managers for every event may create events (the API checks too). */
export function canCreateEvents(user: SessionUser | null): boolean {
  return Boolean(user && (user.roles.includes('admin') || user.roles.includes('event-manager')))
}

/** FaithTech admins (the API checks too). */
export function isAdmin(user: SessionUser | null): boolean {
  return Boolean(user?.roles.includes('admin'))
}

export const linkClass = cn('rounded-sm text-link underline underline-offset-4', focusRing)

/**
 * Whether to warn about capacity: only while AI access is still to come or open. Once it has
 * closed (also early, before the event starts) the event needs nothing more (#33).
 */
export function overCapacity(event: Pick<EventItem, 'capacity' | 'status'>): boolean {
  return event.capacity.status === 'warning' && event.status !== 'ended'
}
