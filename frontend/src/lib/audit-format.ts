/**
 * Audit details in plain words, everywhere they are shown (the console's activity log, the AI
 * gateway's change log; #37, #44): times in a named time zone, never raw ISO or UTC; stored
 * codes ("event_manager") as words; ids nobody can read left out.
 */

const ISO_TIME = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$/
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
/** A stored code: lower case words joined by _ ("event_manager"). Names like "pool-1" aren't. */
const CODE = /^[a-z]+(_[a-z0-9]+)+$/

/** Codes with words of their own; any other code reads as its words ("Board per team"). */
const CODES: Record<string, string> = {
  admin: 'Admin',
  event_manager: 'Event manager',
  'event-manager': 'Event manager',
  participant: 'Participant',
  board_per_team: 'A board for each team',
  frame_per_team: 'One shared board',
  in_progress: 'In progress',
  not_started: 'Not started',
}

export function isIsoTime(value: string): boolean {
  return ISO_TIME.test(value) && !Number.isNaN(Date.parse(value))
}

export function isId(value: string): boolean {
  return UUID.test(value)
}

/** The zone's own name, or the browser's when none is given. */
export function zoneOf(timeZone?: string): string {
  return timeZone ?? Intl.DateTimeFormat().resolvedOptions().timeZone
}

/** "Sun 10 Mar 2030, 18:05 (Asia/Beirut)": a moment, in a time zone people can see. */
export function formatAuditTime(iso: string, timeZone?: string): string {
  const zone = zoneOf(timeZone)
  const when = new Intl.DateTimeFormat('en-GB', {
    timeZone: zone,
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(new Date(iso))
  return `${when.replace(/^(\w+),/, '$1')} (${zone})`
}

/** "event_manager" → "Event manager"; other text (a name, a slug) as it is. */
export function humanCode(value: string): string {
  const known = CODES[value]
  if (known) return known
  if (!CODE.test(value)) return value
  const words = value.replace(/[_-]/g, ' ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}

/**
 * One stored text value in plain words: a time in the zone, a code as words, an id nobody can
 * read as `null` (leave it out).
 */
export function humanText(value: string, timeZone?: string): string | null {
  if (isIsoTime(value)) return formatAuditTime(value, timeZone)
  if (isId(value)) return null
  return humanCode(value)
}
