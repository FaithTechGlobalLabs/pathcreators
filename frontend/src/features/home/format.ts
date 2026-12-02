/** Where "Invite people" goes: the console's invite panel (its old anchor keeps working). */
export const INVITE_PEOPLE_PATH = '/console#panel-invite-people'

/**
 * The console for one event. TODO(console): `/console/${eventId}` once the console takes the
 * event from the address (the console split); until then the console opens on the live event.
 */
export function consoleHref(eventId: string): string {
  return eventId ? '/console' : '/console'
}

/** "Good morning" by the person's own clock; late night still counts as evening. */
export function greeting(now: Date = new Date()): string {
  const hour = now.getHours()
  if (hour < 5) return 'Good evening'
  if (hour < 12) return 'Good morning'
  if (hour < 18) return 'Good afternoon'
  return 'Good evening'
}
