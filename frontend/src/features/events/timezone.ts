/**
 * Event times are stored in UTC but entered and shown in the event's own IANA time zone, so a
 * manager in London setting up Build Night Beirut types Beirut times. Plain `Intl`, no library.
 */

const WALL_TIME = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/

function formatter(timeZone: string) {
  return new Intl.DateTimeFormat('en-US', {
    timeZone,
    hourCycle: 'h23',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

function wallParts(ms: number, timeZone: string) {
  const parts = Object.fromEntries(
    formatter(timeZone)
      .formatToParts(new Date(ms))
      .map((part) => [part.type, part.value]),
  )
  return {
    year: Number(parts.year),
    month: Number(parts.month),
    day: Number(parts.day),
    hour: Number(parts.hour),
    minute: Number(parts.minute),
    second: Number(parts.second),
  }
}

/** How far `timeZone` is ahead of UTC at the instant `ms`, in milliseconds. */
function offsetAt(ms: number, timeZone: string): number {
  const p = wallParts(ms, timeZone)
  return Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second) - ms
}

export function isTimeZone(name: string): boolean {
  if (!name) return false
  try {
    formatter(name)
    return true
  } catch {
    return false
  }
}

/**
 * A `datetime-local` value (`2030-03-10T18:00`) read as wall-clock time in `timeZone`, as a UTC
 * instant in milliseconds; NaN if it isn't a complete date and time.
 */
export function wallTimeToInstant(value: string, timeZone: string): number {
  const match = WALL_TIME.exec(value)
  if (!match || !isTimeZone(timeZone)) return Number.NaN
  const [, y, mo, d, h, mi] = match.map(Number) as [number, number, number, number, number, number]
  const asUtc = Date.UTC(y, mo - 1, d, h, mi)
  let instant = asUtc - offsetAt(asUtc, timeZone)
  // Near a daylight-saving change the offset at the guess can differ; one correction settles it.
  const offset = offsetAt(instant, timeZone)
  if (asUtc - offset !== instant) instant = asUtc - offset
  return instant
}

/** `wallTimeToInstant` as an ISO string with `Z`, for the API. */
export function wallTimeToIso(value: string, timeZone: string): string {
  return new Date(wallTimeToInstant(value, timeZone)).toISOString()
}

/** An ISO instant as a `datetime-local` value in `timeZone`. */
export function isoToWallTime(iso: string, timeZone: string): string {
  const p = wallParts(Date.parse(iso), timeZone)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${String(p.year)}-${pad(p.month)}-${pad(p.day)}T${pad(p.hour)}:${pad(p.minute)}`
}

/** Every zone the browser knows, with UTC first, plus `extra` (an event's saved zone). */
export function timeZoneOptions(extra?: string): string[] {
  const known =
    typeof Intl.supportedValuesOf === 'function' ? Intl.supportedValuesOf('timeZone') : []
  const zones = new Set(['UTC', ...known])
  if (extra && isTimeZone(extra)) zones.add(extra)
  return [...zones]
}
