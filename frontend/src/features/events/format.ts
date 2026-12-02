/** How event times and numbers read on screen. Times are shown in the event's time zone. */

function dateTime(timeZone: string) {
  return new Intl.DateTimeFormat('en-GB', {
    timeZone,
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function dayKey(date: Date, timeZone: string): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone, dateStyle: 'short' }).format(date)
}

export function formatDateTime(iso: string, timeZone: string): string {
  return dateTime(timeZone).format(new Date(iso))
}

/** `Fri, 10 Mar 2030, 18:00 to 23:30`, or both dates when they differ (in `timeZone`). */
export function formatRange(fromIso: string, toIso: string, timeZone: string): string {
  const from = new Date(fromIso)
  const to = new Date(toIso)
  const sameDay = dayKey(from, timeZone) === dayKey(to, timeZone)
  const end = sameDay
    ? new Intl.DateTimeFormat('en-GB', { timeZone, hour: '2-digit', minute: '2-digit' }).format(to)
    : dateTime(timeZone).format(to)
  return `${dateTime(timeZone).format(from)} to ${end}`
}

export function formatNumber(value: number): string {
  return value.toLocaleString('en-US')
}

function shortDateTime(timeZone: string) {
  return new Intl.DateTimeFormat('en-GB', {
    timeZone,
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  })
}

/** `Sat 19 Dec, 10:00`: no year, for lists and headers (in `timeZone`). */
export function formatShort(iso: string, timeZone: string): string {
  return shortDateTime(timeZone)
    .format(new Date(iso))
    .replace(/^(\w+),/, '$1')
}

/** `Sat 19 Dec, 10:00 – 19:00`, or `Sat 19 Dec, 10:00 – Sun 20 Dec, 19:00` across days. */
export function formatShortRange(fromIso: string, toIso: string, timeZone: string): string {
  const sameDay = dayKey(new Date(fromIso), timeZone) === dayKey(new Date(toIso), timeZone)
  const end = sameDay
    ? new Intl.DateTimeFormat('en-GB', { timeZone, hour: '2-digit', minute: '2-digit' }).format(
        new Date(toIso),
      )
    : formatShort(toIso, timeZone)
  return `${formatShort(fromIso, timeZone)} – ${end}`
}

/** `Asia/Amman` → `Amman time`; `UTC` stays `UTC`. */
export function zoneLabel(timeZone: string): string {
  const city = timeZone.split('/').pop()?.replace(/_/g, ' ')
  return city && city !== timeZone ? `${city} time` : timeZone
}
