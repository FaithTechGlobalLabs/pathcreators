import { Badge } from '../../components/ui/badge'
import type { EventItem } from './api'

const STATUS = {
  upcoming: { label: 'Upcoming', variant: 'info' },
  open: { label: 'AI access open', variant: 'success' },
  ended: { label: 'Ended', variant: 'secondary' },
} as const

export function EventStatusBadge({ status }: { status: EventItem['status'] }) {
  const { label, variant } = STATUS[status]
  return <Badge variant={variant}>{label}</Badge>
}
