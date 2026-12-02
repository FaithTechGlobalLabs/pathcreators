import { cn } from '../../components/cn'

/**
 * A calendar tile: the month over the day, in the event's own time zone ("Dec / 19"). It is
 * decorative next to a date written out in full, so screen readers skip it.
 * (Local to this area: components/ui has no date tile yet.)
 */
export function DateBlock({
  iso,
  timeZone,
  size = 'default',
  muted = false,
  className,
}: {
  iso: string
  timeZone: string
  size?: 'sm' | 'default'
  /** Greyed out, for something already over. */
  muted?: boolean
  className?: string
}) {
  const date = new Date(iso)
  const month = new Intl.DateTimeFormat('en-GB', { timeZone, month: 'short' }).format(date)
  const day = new Intl.DateTimeFormat('en-GB', { timeZone, day: 'numeric' }).format(date)
  return (
    <span
      aria-hidden="true"
      data-slot="date-block"
      className={cn(
        'flex shrink-0 flex-col items-center justify-center overflow-hidden rounded-lg border bg-surface text-center leading-none',
        size === 'sm' ? 'size-11' : 'size-14',
        className,
      )}
    >
      <span
        className={cn(
          // Yellow is for the primary action only (brand), so the tile stays neutral.
          'w-full border-b bg-subtle py-1 text-[0.6875rem] font-semibold text-muted-foreground',
        )}
      >
        {month}
      </span>
      <span
        className={cn(
          'flex flex-1 items-center font-display font-medium tabular-nums',
          size === 'sm' ? 'text-lg' : 'text-2xl',
          muted ? 'text-muted-foreground' : 'text-foreground',
        )}
      >
        {day}
      </span>
    </span>
  )
}
