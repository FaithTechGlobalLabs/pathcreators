import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Route } from 'lucide-react'
import { useId, useState, type SubmitEvent } from 'react'
import { Link } from 'react-router'

import { hasAnyRole } from '../../../app/auth/roles'
import { ApiError, sendJson, useCurrentUser } from '../../../app/auth/session'
import { Alert, AlertDescription } from '../../../components/ui/alert'
import { Badge } from '../../../components/ui/badge'
import { Button } from '../../../components/ui/button'
import { EmptyState } from '../../../components/ui/empty-state'
import { FormField } from '../../../components/ui/form-field'
import { Input } from '../../../components/ui/input'
import { inputClasses } from '../../../components/ui/styles'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '../../../components/ui/table'
import { ConfirmDialog } from '../../../components/ui/confirm-dialog'
import { useChosenEvent } from '../layout/console-event'
import { SectionSkeleton } from '../layout/_states'
import type { ConsolePanel } from '../registry'
import {
  BASE,
  TYPE_LABELS,
  USAGE_POLL_MS,
  choiceFrom,
  describeAttempt,
  getJson,
  messageFor,
  policyKey,
  tiersFrom,
  usageKey,
  type Policy,
  type RoutingUsage,
} from './_ai-routing-api'

/**
 * Upstreams and routing (E06.S7, GW-12 … GW-15, C-12).
 *
 * - Everyone who runs the event sees which upstream served each request, and usage per
 *   upstream. A request that failed over shows the upstreams it tried first.
 * - Admins choose the event's routing: the primary tier and the fallback order, which kinds of
 *   upstream may serve, which models builders may ask for and the default model (E12.S4). An
 *   other provider can only be picked once its capability test passed (the API refuses
 *   otherwise and says why). Every change is confirmed first.
 * - The upstream pool, keys, prices and capacity live in AI gateway settings
 *   (`/admin/ai-gateway`, E12.S4); admins get a link.
 */

/** "Not used", "Primary", "Fallback 1"… for any tier (an upstream's own tier may be higher). */
function tierLabel(tier: number): string {
  return tier <= 0 ? 'Not used' : tier === 1 ? 'Primary' : `Fallback ${String(tier - 1)}`
}

/** The roles to pick from, including `current` if it is beyond the usual four. */
function tierOptions(current: number) {
  return current > TIER_OPTIONS.length - 1
    ? [...TIER_OPTIONS, { value: current, label: tierLabel(current) }]
    : TIER_OPTIONS
}

const TIER_OPTIONS = [
  { value: 0, label: 'Not used' },
  { value: 1, label: 'Primary' },
  { value: 2, label: 'Fallback 1' },
  { value: 3, label: 'Fallback 2' },
  { value: 4, label: 'Fallback 3' },
]

const quiet = { updateSession: false } as const

function formatTime(iso: string): string {
  return new Date(iso).toLocaleTimeString(undefined, { timeStyle: 'medium' })
}

function usd(value: number): string {
  return `$${value.toFixed(value < 0.01 && value > 0 ? 4 : 2)}`
}

function RequestLog({ eventId }: { eventId: string }) {
  const usage = useQuery({
    queryKey: usageKey(eventId),
    queryFn: () => getJson<RoutingUsage>(`${BASE}/events/${eventId}/usage?limit=50`),
    refetchInterval: USAGE_POLL_MS,
  })
  const [all, setAll] = useState(false)
  if (usage.isPending) return <SectionSkeleton label="Loading requests" rows={3} />
  if (usage.isError) {
    return (
      <Alert variant="destructive" role="alert">
        <AlertDescription>{messageFor(usage.error)}</AlertDescription>
      </Alert>
    )
  }
  const { by_upstream: totals, recent } = usage.data
  if (recent.length === 0 && totals.length === 0) {
    return (
      <EmptyState
        icon={<Route />}
        title="No requests yet"
        description="Once builders use Claude, each request shows here with the upstream that served it, and the totals per upstream add up."
      />
    )
  }
  return (
    <div className="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-4">
      {totals.length === 0 ? (
        // Never a table of blank cells: the totals are the gateway's own count (R-43).
        <EmptyState
          headingLevel={3}
          icon={<Route />}
          title="No requests counted per upstream yet"
          description="The gateway adds each request it serves to these totals. Requests it didn't serve itself, such as demo data, aren't counted."
          data-testid="upstream-totals-empty"
        />
      ) : (
        <Table aria-label="Usage per upstream" scrollLabel="Usage per upstream, scrollable">
          <TableHeader>
            <TableRow>
              <TableHead>Upstream</TableHead>
              <TableHead>Model served</TableHead>
              <TableHead className="text-right">Requests</TableHead>
              <TableHead className="text-right">Tokens in / out</TableHead>
              <TableHead className="text-right">Cost</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {totals.map((u) => (
              <TableRow key={`${u.upstream}-${u.served_model}`}>
                <TableCell className="font-medium">{u.upstream}</TableCell>
                <TableCell>{u.served_model}</TableCell>
                <TableCell className="text-right">{u.requests}</TableCell>
                <TableCell className="text-right">
                  {u.input_tokens + u.cache_read_tokens + u.cache_write_tokens} / {u.output_tokens}
                </TableCell>
                <TableCell className="text-right">{usd(u.cost_usd)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {recent.length === 0 ? (
        <p className="text-sm text-muted-foreground">No recent requests to show.</p>
      ) : (
        <Table aria-label="Latest requests" scrollLabel="Latest requests, scrollable">
          <TableHeader>
            <TableRow>
              <TableHead>Time</TableHead>
              <TableHead>Team</TableHead>
              <TableHead>Served by</TableHead>
              <TableHead>Result</TableHead>
              <TableHead className="text-right">Cost</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {(all ? recent : recent.slice(0, 10)).map((r, i) => {
              const tried = r.attempts.filter((a) => !a.endsWith(':ok')).map(describeAttempt)
              return (
                <TableRow key={`${r.occurred_at}-${String(i)}`}>
                  <TableCell>{formatTime(r.occurred_at)}</TableCell>
                  <TableCell>{r.team_name}</TableCell>
                  <TableCell>
                    <span className="font-medium">{r.upstream || 'none available'}</span>
                    {tried.length > 0 && (
                      <span className="block text-xs text-muted-foreground">
                        after: {tried.join(', ')}
                      </span>
                    )}
                  </TableCell>
                  <TableCell>{r.outcome === 'ok' ? 'OK' : r.outcome.replace(/_/g, ' ')}</TableCell>
                  <TableCell className="text-right">{usd(r.cost_usd)}</TableCell>
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
      )}
      {recent.length > 10 && (
        <div>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              setAll(!all)
            }}
          >
            {all ? 'Show the latest 10' : `Show all ${String(recent.length)}`}
          </Button>
        </div>
      )}
    </div>
  )
}

function EventRouting({ eventId, isAdmin }: { eventId: string; isAdmin: boolean }) {
  const policy = useQuery({
    queryKey: policyKey(eventId),
    queryFn: () => getJson<Policy>(`${BASE}/events/${eventId}/policy`),
  })
  if (policy.isPending) return <SectionSkeleton label="Loading routing" rows={3} />
  if (policy.isError) {
    return (
      <Alert variant="destructive" role="alert">
        <AlertDescription>{messageFor(policy.error)}</AlertDescription>
      </Alert>
    )
  }
  return <PolicyForm key={eventId} eventId={eventId} isAdmin={isAdmin} policy={policy.data} />
}

function PolicyForm({
  eventId,
  isAdmin,
  policy: current,
}: {
  eventId: string
  isAdmin: boolean
  policy: Policy
}) {
  const client = useQueryClient()
  const ids = useId()
  const policy = { data: current }
  const [choice, setChoice] = useState<Record<string, number>>(() => choiceFrom(current))
  const [types, setTypes] = useState<string[]>(current.allowed_types)
  const [models, setModels] = useState(current.allowed_models.join(', '))
  const [defaultModel, setDefaultModel] = useState(current.default_model ?? '')
  const [fields, setFields] = useState<Readonly<Record<string, string>>>({})
  const [saved, setSaved] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const allowed = models
    .split(',')
    .map((m) => m.trim())
    .filter(Boolean)
  const tiers = tiersFrom(choice)

  function review(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    setSaved(false)
    setFields(allowed.length === 0 ? { allowed_models: 'Allow at least one model.' } : {})
    if (allowed.length > 0) setConfirming(true)
  }

  async function save() {
    try {
      const next = await sendJson<Policy>(
        client,
        'PUT',
        `${BASE}/events/${eventId}/policy`,
        {
          tiers,
          allowed_types: types,
          allowed_models: allowed,
          default_model: defaultModel.trim() || null,
        },
        quiet,
      )
      client.setQueryData(policyKey(eventId), next)
      setSaved(true)
    } catch (caught) {
      // Mark every field the API names, and keep the dialog open with its message.
      if (caught instanceof ApiError) setFields(caught.fields)
      throw caught
    }
  }

  const SHOWN = ['allowed_types', 'allowed_models', 'default_model']
  const formErrors = Object.entries(fields)
    .filter(([field]) => !SHOWN.includes(field))
    .map(([, message]) => message)

  return (
    <form onSubmit={review} className="space-y-3" noValidate>
      <p className="text-sm text-muted-foreground">
        {policy.data.custom
          ? 'This event has its own routing. Changes reach the gateway within seconds.'
          : 'This event uses the default: every enabled upstream serves at its own tier.'}
      </p>
      {saved && (
        <Alert>
          <AlertDescription>Saved. The gateway uses it from the next request.</AlertDescription>
        </Alert>
      )}
      {formErrors.map((message) => (
        <Alert key={message} variant="destructive" role="alert">
          <AlertDescription>{message}</AlertDescription>
        </Alert>
      ))}
      <Table
        aria-label="Upstreams for this event"
        scrollLabel="Upstreams for this event, scrollable"
      >
        <TableHeader>
          <TableRow>
            <TableHead>Upstream</TableHead>
            <TableHead>Role</TableHead>
            <TableHead>Serves this event?</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {policy.data.effective.length === 0 && (
            <TableRow>
              <TableCell colSpan={3} className="py-6 text-center text-muted-foreground">
                No upstreams yet. A FaithTech admin adds them in AI gateway settings; then they show
                here to route.
              </TableCell>
            </TableRow>
          )}
          {policy.data.effective.map((status) => {
            const u = { name: status.upstream, type: status.type }
            return (
              <TableRow key={u.name}>
                <TableCell>
                  <span className="font-medium">{u.name}</span>
                  <span className="block text-xs text-muted-foreground">
                    {TYPE_LABELS[u.type] ?? u.type}
                  </span>
                </TableCell>
                <TableCell>
                  {isAdmin ? (
                    <select
                      aria-label={`Role of ${u.name}`}
                      className={inputClasses + ' h-9'}
                      value={choice[u.name] ?? 0}
                      onChange={(e) => {
                        setChoice({ ...choice, [u.name]: Number(e.target.value) })
                      }}
                    >
                      {tierOptions(choice[u.name] ?? 0).map((o) => (
                        <option key={o.value} value={o.value}>
                          {o.label}
                        </option>
                      ))}
                    </select>
                  ) : (
                    tierLabel(status.serves ? (status.tier ?? 0) : 0)
                  )}
                </TableCell>
                <TableCell>
                  {status.serves ? (
                    <Badge variant="success">Yes, tier {status.tier}</Badge>
                  ) : (
                    <span className="text-sm text-muted-foreground">No: {status.reason}</span>
                  )}
                </TableCell>
              </TableRow>
            )
          })}
        </TableBody>
      </Table>
      {isAdmin && (
        <>
          <fieldset
            className="space-y-1"
            aria-invalid={fields.allowed_types ? true : undefined}
            aria-describedby={fields.allowed_types ? `${ids}-types-error` : `${ids}-types`}
          >
            <legend className="text-sm font-medium">Kinds of upstream allowed</legend>
            {Object.entries(TYPE_LABELS).map(([value, label]) => (
              <label key={value} className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={types.includes(value)}
                  onChange={(e) => {
                    setTypes(
                      e.target.checked ? [...types, value] : types.filter((t) => t !== value),
                    )
                  }}
                />
                {label}
              </label>
            ))}
            <p id={`${ids}-types`} className="text-xs text-muted-foreground">
              Other providers also need a passing capability test before they can serve.
            </p>
            {fields.allowed_types && (
              <p id={`${ids}-types-error`} className="text-sm font-medium text-destructive">
                {fields.allowed_types}
              </p>
            )}
          </fieldset>
          <FormField
            label="Models builders may use"
            description="Comma-separated patterns, for example claude-*."
            error={fields.allowed_models}
          >
            <Input
              value={models}
              onChange={(e) => {
                setModels(e.target.value)
              }}
            />
          </FormField>
          <FormField
            label="Default model"
            description="Served instead when a builder asks for a model that isn't allowed. Empty: such requests are refused."
            error={fields.default_model}
          >
            <Input
              value={defaultModel}
              placeholder="claude-sonnet-4-5"
              onChange={(e) => {
                setDefaultModel(e.target.value)
              }}
            />
          </FormField>
          <Button type="submit">Save routing</Button>
          <ConfirmDialog
            describeError={messageFor}
            open={confirming}
            onOpenChange={setConfirming}
            title="Change this event's routing?"
            description={`${
              tiers.length > 0
                ? `Primary: ${tiers[0]?.join(', ') ?? ''}${
                    tiers.length > 1
                      ? `; then ${tiers
                          .slice(1)
                          .map((t) => t.join(', '))
                          .join('; then ')}`
                      : ''
                  }.`
                : 'Every enabled upstream serves at its own tier.'
            } Models: ${allowed.join(', ')}${defaultModel.trim() ? `, default ${defaultModel.trim()}` : ''}. The gateway uses it within seconds.`}
            confirmLabel="Save routing"
            pendingLabel="Saving…"
            onConfirm={save}
          />
        </>
      )}
    </form>
  )
}

function AiRouting() {
  const user = useCurrentUser()
  const isAdmin = Boolean(user) && hasAnyRole(user, ['admin'])
  const event = useChosenEvent()
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-section">
      <section
        aria-labelledby="ai-routing-requests"
        className="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-3"
      >
        <h2 id="ai-routing-requests" className="type-h3">
          Which upstream served each request
        </h2>
        <RequestLog eventId={event.id} />
      </section>
      <section
        aria-labelledby="ai-routing-policy"
        className="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-3"
      >
        <h2 id="ai-routing-policy" className="type-h3">
          Routing for {event.name}
        </h2>
        <EventRouting eventId={event.id} isAdmin={isAdmin} />
      </section>
      {isAdmin && (
        <p className="text-sm">
          Add, edit or disable upstreams, rotate their keys and set prices and capacity in{' '}
          <Link to="/admin/ai-gateway" className="text-link underline underline-offset-4">
            AI gateway settings
          </Link>
          .
        </p>
      )}
    </div>
  )
}

export const panel: ConsolePanel = {
  id: 'ai-routing',
  title: 'AI upstreams and routing',
  order: 0,
  section: 'routing',
  Component: AiRouting,
}
