import type { SessionUser } from './session'

/** Role names match the API (and the nav registry's `roles` hint). */
export const ROLE_LABELS: Record<string, string> = {
  admin: 'FaithTech admin',
  'event-manager': 'Event manager',
  leader: 'Team leader',
  builder: 'Builder',
  member: 'Team member',
  participant: 'Participant',
}

export function roleLabel(role: string): string {
  return ROLE_LABELS[role] ?? role
}

/** The role to show next to someone's name: the most powerful one they have. */
export function primaryRole(user: SessionUser): string {
  return user.roles[0] ?? 'participant'
}

/**
 * Whether `user` may see something restricted to `roles`. No `roles` means everyone, signed in
 * or not. Admins see everything. The API enforces the same rules; this only hides what would
 * be refused anyway.
 */
export function hasAnyRole(
  user: SessionUser | null | undefined,
  roles: readonly string[] | undefined,
): boolean {
  if (!roles || roles.length === 0) return true
  if (!user) return false
  if (user.roles.includes('admin')) return true
  // A role held for one event counts too: an event manager of one event sees the console.
  // Which events they can act on is checked by the API on every call.
  const held = new Set([...user.roles, ...user.event_roles.map((grant) => grant.role)])
  return roles.some((role) => held.has(role))
}

export function visibleTo<T extends { roles?: readonly string[] }>(
  items: readonly T[],
  user: SessionUser | null | undefined,
): T[] {
  return items.filter((item) => hasAnyRole(user, item.roles))
}
