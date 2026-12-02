import { useQuery, useQueryClient } from '@tanstack/react-query'
import { GaugeIcon } from 'lucide-react'
import { useState } from 'react'

import { sendJson } from '../../app/auth/session'
import { Alert, AlertDescription } from '../../components/ui/alert'
import { EmptyState } from '../../components/ui/empty-state'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '../../components/ui/table'
import { ConfirmButton } from '../../components/ui/confirm-dialog'
import { LiveStatus } from '../../components/ui/status-dot'
import { TableSkeleton } from './_parts'
import {
  ADMIN,
  KEYS,
  ROUTING,
  formatNumber,
  getJson,
  healthLabel,
  healthStatus,
  messageFor,
  quiet,
  refreshAll,
  type Capacity as CapacityData,
  type Upstream,
} from './api'

/**
 * Capacity settings from upstream limits (EVT-02, GW-12, E12.S4). Each upstream declares its
 * account's limits; the enabled ones add up to the capacity every event estimate uses. A
 * measure no upstream declares falls back to the configured figure.
 */

const LIMITS = [
  { key: 'requests_per_minute', label: 'Requests per minute' },
  { key: 'tokens_per_minute', label: 'Tokens per minute' },
  { key: 'concurrency', label: 'Requests at the same time' },
  { key: 'weight', label: 'Share of the load (weight)' },
] as const

type LimitKey = (typeof LIMITS)[number]['key']

const MEASURES = [
  { key: 'ai_requests_per_hour', label: 'AI requests per hour' },
  { key: 'ai_tokens_per_hour', label: 'AI tokens per hour' },
  { key: 'ai_concurrent_builders', label: 'Builders at the same time' },
  { key: 'design_requests_per_hour', label: 'Design calls per hour' },
] as const

export function Capacity() {
  const capacity = useQuery({
    queryKey: KEYS.capacity,
    queryFn: () => getJson<CapacityData>(`${ADMIN}/capacity`),
  })
  if (capacity.isPending) return <TableSkeleton label="Loading capacity" rows={4} />
  if (capacity.isError) {
    return (
      <Alert variant="destructive" role="alert">
        <AlertDescription>{messageFor(capacity.error)}</AlertDescription>
      </Alert>
    )
  }
  const data = capacity.data
  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        Event pages warn when an event could need more than this (busiest hour counted as{' '}
        {data.peak_factor}× the average).
      </p>
      <Table aria-label="Capacity events are checked against" scrollLabel="Capacity, scrollable">
        <TableHeader>
          <TableRow>
            <TableHead>Measure</TableHead>
            <TableHead className="text-right">Capacity</TableHead>
            <TableHead>Comes from</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {MEASURES.map((m) => (
            <TableRow key={m.key}>
              <TableCell>{m.label}</TableCell>
              <TableCell className="text-right">{formatNumber(data.pool[m.key])}</TableCell>
              <TableCell>
                {data.from_upstreams.includes(m.key) ? 'Upstream limits' : 'Server settings'}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <h3 className="type-h3 mt-4">Limits per upstream</h3>
      {data.upstreams.length === 0 ? (
        <EmptyState
          icon={<GaugeIcon />}
          headingLevel={4}
          title="No upstreams yet"
          description="Events are checked against the server settings until upstreams declare their limits. Add one under Upstream pool."
        />
      ) : (
        <Table aria-label="Limits per upstream">
          <TableHeader>
            <TableRow>
              <TableHead>Upstream</TableHead>
              {LIMITS.map((l) => (
                <TableHead key={l.key} className="text-right">
                  {l.label}
                </TableHead>
              ))}
              <TableHead>Status</TableHead>
              <TableHead>
                <span className="sr-only">Actions</span>
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {data.upstreams.map((u) => {
              const health = healthLabel({ enabled: u.enabled, state: u.health })
              return (
                <TableRow key={u.name}>
                  <TableCell className="font-medium">
                    {u.name}
                    <span className="block text-xs text-muted-foreground">tier {u.tier}</span>
                  </TableCell>
                  {LIMITS.map((l) => (
                    <TableCell key={l.key} className="text-right">
                      {formatNumber(u[l.key])}
                    </TableCell>
                  ))}
                  <TableCell>
                    <LiveStatus status={healthStatus({ enabled: u.enabled, state: u.health })}>
                      {health.text}
                    </LiveStatus>
                  </TableCell>
                  <TableCell>
                    <EditLimits
                      name={u.name}
                      current={Object.fromEntries(LIMITS.map((l) => [l.key, u[l.key]]))}
                    />
                  </TableCell>
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
      )}
    </div>
  )
}

function toText(current: Record<string, number | null>): Record<LimitKey, string> {
  return Object.fromEntries(
    LIMITS.map((l) => [l.key, current[l.key] === null ? '' : String(current[l.key])]),
  ) as Record<LimitKey, string>
}

function EditLimits({ name, current }: { name: string; current: Record<string, number | null> }) {
  const client = useQueryClient()
  const [draft, setDraft] = useState(() => toText(current))
  const invalid = LIMITS.filter((l) => draft[l.key].trim() && !/^\d+$/.test(draft[l.key].trim()))

  return (
    <ConfirmButton
      describeError={messageFor}
      label="Edit limits"
      accessibleLabel={`Edit limits of ${name}`}
      title={`Limits of ${name}`}
      description="Use the limits of the provider account behind this upstream. Leave a field empty if you don't know it."
      confirmLabel="Save limits"
      pendingLabel="Saving…"
      canConfirm={invalid.length === 0}
      onClose={() => {
        setDraft(toText(current))
      }}
      onConfirm={async () => {
        // Keep limits this screen doesn't show (set through the API or the CLI).
        const upstream = (await getJson<Upstream[]>(`${ROUTING}/upstreams`)).find(
          (u) => u.name === name,
        )
        const shown = new Set<string>(LIMITS.map((l) => l.key))
        const limits: Record<string, number> = Object.fromEntries(
          Object.entries(upstream?.limits ?? {}).filter(([key]) => !shown.has(key)),
        )
        for (const l of LIMITS) {
          const value = draft[l.key].trim()
          if (value) limits[l.key] = Number(value)
        }
        await sendJson<Upstream>(
          client,
          'PATCH',
          `${ROUTING}/upstreams/${encodeURIComponent(name)}`,
          { limits },
          quiet,
        )
        await refreshAll(client)
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        {LIMITS.map((l) => (
          <FormField
            key={l.key}
            label={l.label}
            error={invalid.includes(l) ? 'Use a whole number, or leave it empty.' : undefined}
          >
            <Input
              inputMode="numeric"
              value={draft[l.key]}
              onChange={(e) => {
                setDraft({ ...draft, [l.key]: e.target.value })
              }}
            />
          </FormField>
        ))}
      </div>
    </ConfirmButton>
  )
}
