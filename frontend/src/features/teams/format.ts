import { cn } from '../../components/cn'
import { focusRing } from '../../components/ui/styles'

/** `Sun, 10 Mar 2030, 18:00`, in the event's own time zone. */
export function formatWhen(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat('en-GB', {
    timeZone,
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(new Date(iso))
}

export const linkClass = cn('rounded-sm text-link underline underline-offset-4', focusRing)
