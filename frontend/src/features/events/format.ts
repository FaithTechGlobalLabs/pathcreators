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
