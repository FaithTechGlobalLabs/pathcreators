import { Badge } from '../../components/ui/badge'
import type { Team } from './api'

const STATUS = {
  pending: { label: 'Waiting for approval', variant: 'info' },
  approved: { label: 'Approved', variant: 'success' },
  rejected: { label: 'Not approved', variant: 'destructive' },
  withdrawn: { label: 'Withdrawn', variant: 'secondary' },
} as const

export function TeamStatusBadge({ status }: { status: Team['status'] }) {
  const { label, variant } = STATUS[status]
  return <Badge variant={variant}>{label}</Badge>
}
