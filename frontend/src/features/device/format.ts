/** "10 Mar 2030, 18:00 to 11 Mar 2030, 00:00, your time (Europe/London)": in this computer's
 * time zone, which it names (#29). */
export function formatWindow(opens: string, closes: string, timeZone?: string): string {
  const fmt = new Intl.DateTimeFormat('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
    timeZone,
  })
  const zone = timeZone ?? fmt.resolvedOptions().timeZone
  return `${fmt.format(new Date(opens))} to ${fmt.format(new Date(closes))}, your time (${zone})`
}
