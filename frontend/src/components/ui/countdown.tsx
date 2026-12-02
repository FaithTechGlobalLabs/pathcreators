import { useEffect, useState } from 'react'

import { cn } from '../cn'

/** "2 h 50 m", "45 m", "under a minute"; days for long spans ("3 d 4 h"). */
function formatRemaining(ms: number): string {
  const minutes = Math.floor(ms / 60_000)
  if (minutes < 1) return 'under a minute'
  const days = Math.floor(minutes / 1440)
  const hours = Math.floor((minutes % 1440) / 60)
  const mins = minutes % 60
  if (days > 0) return hours > 0 ? `${String(days)} d ${String(hours)} h` : `${String(days)} d`
  if (hours > 0) return mins > 0 ? `${String(hours)} h ${String(mins)} m` : `${String(hours)} h`
  return `${String(mins)} m`
}

/** Spoken form: "2 hours 50 minutes". */
function spokenRemaining(ms: number): string {
  return formatRemaining(ms)
    .replace(/(\d+) d\b/, (_, n: string) => `${n} ${n === '1' ? 'day' : 'days'}`)
    .replace(/(\d+) h\b/, (_, n: string) => `${n} ${n === '1' ? 'hour' : 'hours'}`)
    .replace(/(\d+) m\b/, (_, n: string) => `${n} ${n === '1' ? 'minute' : 'minutes'}`)
}

/**
 * Time left until `to`, updated once a minute: "2 h 50 m left". A `<time>` element with the end
 * time; screen readers get the long form ("2 hours 50 minutes left") and are NOT interrupted
 * every minute (no live region). When it's over it shows `endedText`.
 */
export function Countdown({
  to,
  suffix = 'left',
  endedText = 'Time is up',
  warnBelowMinutes,
  className,
  long = false,
  now: fixedNow,
}: {
  to: Date | string
  /** Spell the units out ("1 day 1 hour left"): for big type, where "1 d 1 h" reads as "1d1h". */
  long?: boolean
  suffix?: string
  endedText?: string
  /** Turn amber below this many minutes. */
  warnBelowMinutes?: number
  className?: string
  /** A fixed "now" (tests and previews); otherwise the clock, refreshed every minute. */
  now?: Date
}) {
  const end = typeof to === 'string' ? new Date(to) : to
  const [tick, setTick] = useState(() => Date.now())
  useEffect(() => {
    if (fixedNow) return
    const timer = setInterval(() => {
      setTick(Date.now())
    }, 60_000)
    return () => {
      clearInterval(timer)
    }
  }, [fixedNow])
  const remaining = end.getTime() - (fixedNow ? fixedNow.getTime() : tick)
  const ended = remaining <= 0
  const warn = !ended && warnBelowMinutes !== undefined && remaining < warnBelowMinutes * 60_000
  return (
    <time
      data-slot="countdown"
      dateTime={end.toISOString()}
      className={cn(
        'tabular-nums',
        warn && 'font-medium text-warning-subtle-foreground',
        ended && 'text-muted-foreground',
        className,
      )}
    >
      {ended ? (
        endedText
      ) : long ? (
        `${spokenRemaining(remaining)} ${suffix}`
      ) : (
        <>
          <span aria-hidden="true">
            {formatRemaining(remaining)} {suffix}
          </span>
          <span className="sr-only">
            {spokenRemaining(remaining)} {suffix}
          </span>
        </>
      )}
    </time>
  )
}
