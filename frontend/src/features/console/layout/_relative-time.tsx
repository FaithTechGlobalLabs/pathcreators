import { Tooltip } from '../../../components/ui/tooltip'
import { exactTime, relativeTime } from './_time'

/** "12 min ago"; the exact time shows on hover and is read out after it. */
export function RelativeTime({
  iso,
  timeZone,
  now,
  className,
}: {
  iso: string
  timeZone?: string
  now?: number
  className?: string
}) {
  const exact = exactTime(iso, timeZone)
  return (
    <Tooltip content={exact} side="top">
      <time dateTime={iso} className={className}>
        {relativeTime(iso, now, timeZone)}
        <span className="sr-only"> ({exact})</span>
      </time>
    </Tooltip>
  )
}
