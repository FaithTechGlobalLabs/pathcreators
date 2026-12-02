import { useQuery } from '@tanstack/react-query'
import { HistoryIcon } from 'lucide-react'

import { Alert, AlertDescription } from '../../components/ui/alert'
import { EmptyState } from '../../components/ui/empty-state'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '../../components/ui/table'
import { ADMIN, KEYS, formatDateTime, getJson, messageFor, type Change } from './api'
import { TableSkeleton } from './_parts'

/** Who changed what on these screens (OPS-03): every change is audited by the API. */

const ACTIONS: Record<string, string> = {
  'upstream.registered': 'Added upstream',
  'upstream.updated': 'Changed upstream',
  'upstream.enabled': 'Enabled upstream',
  'upstream.disabled': 'Disabled upstream',
  'upstream.removed': 'Removed upstream',
  'upstream.capability_tested': 'Ran capability test',
  'routing.policy_created': 'Set event routing',
  'routing.policy_changed': 'Changed event routing',
  'routing.policy_removed': 'Reset event routing',
  'credential.created': 'Added key',
  'credential.rotated': 'Rotated key',
  'credential.rewrapped': 'Re-encrypted key',
  'credential.retired': 'Retired key',
  'credential.restored': 'Restored key',
  'pricing.price_added': 'Added price',
  'pricing.price_withdrawn': 'Withdrew price',
}

function subject(change: Change): string {
  const details = change.details as Record<string, unknown>
  const pick = (key: string) => (typeof details[key] === 'string' ? details[key] : '')
  const name = pick('name') || pick('model')
  const extra =
    change.action === 'upstream.updated' && Array.isArray(details.changed)
      ? ` (${details.changed.map(String).join(', ')})`
      : change.action === 'credential.rotated' && typeof details.version === 'number'
        ? ` (now version ${String(details.version)})`
        : ''
  return `${name}${extra}`
}

export function ChangeLog() {
  const changes = useQuery({
    queryKey: KEYS.changes,
    queryFn: () => getJson<{ entries: Change[] }>(`${ADMIN}/changes?limit=30`),
  })
  if (changes.isPending) return <TableSkeleton label="Loading changes" rows={5} />
  if (changes.isError) {
    return (
      <Alert variant="destructive" role="alert">
        <AlertDescription>{messageFor(changes.error)}</AlertDescription>
      </Alert>
    )
  }
  if (changes.data.entries.length === 0) {
    return (
      <EmptyState
        icon={<HistoryIcon />}
        headingLevel={3}
        title="No changes yet"
        description="Every change to upstreams, keys, prices and routing shows here, with who made it."
      />
    )
  }
  return (
    <Table aria-label="Latest changes" scrollLabel="Latest changes, scrollable">
      <TableHeader>
        <TableRow>
          <TableHead>When</TableHead>
          <TableHead>Who</TableHead>
          <TableHead>What</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {changes.data.entries.map((c) => (
          <TableRow key={c.seq}>
            <TableCell>{formatDateTime(c.at)}</TableCell>
            <TableCell>{c.actor.name}</TableCell>
            <TableCell>
              {ACTIONS[c.action] ?? c.action} <span className="font-medium">{subject(c)}</span>
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}
