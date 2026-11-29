import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Route } from 'lucide-react'
import { useId, useState, type SubmitEvent } from 'react'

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
import { useConsoleEvent } from '../layout/console-event'
import type { ConsolePanel } from '../registry'
import {
  BASE,
  CREDENTIAL_KIND,
  TYPE_LABELS,
  UPSTREAMS_KEY,
  USAGE_POLL_MS,
  choiceFrom,
  describeAttempt,
  getJson,
  healthLabel,
  messageFor,
  policyKey,
  tiersFrom,
  usageKey,
  type Credential,
  type Policy,
  type RoutingUsage,
  type Upstream,
} from './_ai-routing-api'

/**
 * Upstreams and routing (E06.S7, GW-12 … GW-15, C-12).
 *
 * - Everyone who runs the event sees which upstream served each request, and usage per
 *   upstream. A request that failed over shows the upstreams it tried first.
 * - Admins choose the event's routing: the primary tier and the fallback order, which kinds of
 *   upstream may serve and which models builders may ask for. An other provider can only be
 *   picked once its capability test passed (the API refuses otherwise and says why).
 * - Admins add upstreams and switch them on and off. Credentials are picked by name from the
 *   AI provider keys panel; no value is ever shown or sent here.
 */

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
  if (usage.isPending) return <p className="text-sm">Loading requests…</p>
  if (usage.isError) {
    return (
      <Alert variant="destructive" role="alert">
        <AlertDescription>{messageFor(usage.error)}</AlertDescription>
      </Alert>
    )
  }
  if (usage.data.recent.length === 0) {
    return (
      <EmptyState
        icon={<Route />}
        title="No AI requests yet"
        description="Once builders use Claude, each request shows here with the upstream that served it."
      />
    )
  }
  return (
    <div className="space-y-4">
      <Table aria-label="Usage per upstream">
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
          {usage.data.by_upstream.map((u) => (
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
      <Table aria-label="Latest requests">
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
          {usage.data.recent.map((r, i) => {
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
    </div>
  )
}

function EventRouting({ eventId, isAdmin }: { eventId: string; isAdmin: boolean }) {
  const policy = useQuery({
    queryKey: policyKey(eventId),
    queryFn: () => getJson<Policy>(`${BASE}/events/${eventId}/policy`),
  })
  if (policy.isPending) return <p className="text-sm">Loading routing…</p>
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
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const [busy, setBusy] = useState(false)

  async function save(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    setSaved(false)
    try {
      const next = await sendJson<Policy>(
        client,
        'PUT',
        `${BASE}/events/${eventId}/policy`,
        {
          tiers: tiersFrom(choice),
          allowed_types: types,
          allowed_models: models
            .split(',')
            .map((m) => m.trim())
            .filter(Boolean),
        },
        quiet,
      )
      client.setQueryData(policyKey(eventId), next)
      setSaved(true)
    } catch (caught) {
      setError(messageFor(caught))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={(e) => void save(e)} className="space-y-3" noValidate>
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
      {error && (
        <Alert variant="destructive" role="alert">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      <Table aria-label="Upstreams for this event">
        <TableHeader>
          <TableRow>
            <TableHead>Upstream</TableHead>
            <TableHead>Role</TableHead>
            <TableHead>Serves this event?</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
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
                      {TIER_OPTIONS.map((o) => (
                        <option key={o.value} value={o.value}>
                          {o.label}
                        </option>
                      ))}
                    </select>
                  ) : (
                    (TIER_OPTIONS.find((o) => o.value === (status.tier ?? 0))?.label ?? '')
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
          <fieldset className="space-y-1">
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
          </fieldset>
          <FormField
            label="Models builders may use"
            description="Comma-separated patterns, for example claude-*."
          >
            <Input
              value={models}
              onChange={(e) => {
                setModels(e.target.value)
              }}
            />
          </FormField>
          <Button type="submit" disabled={busy}>
            {busy ? 'Saving…' : 'Save routing'}
          </Button>
        </>
      )}
    </form>
  )
}

function UpstreamList({ upstreams }: { upstreams: Upstream[] }) {
  const client = useQueryClient()
  const [error, setError] = useState<string | null>(null)

  async function toggle(u: Upstream) {
    setError(null)
    try {
      await sendJson<Upstream>(
        client,
        'PATCH',
        `${BASE}/upstreams/${encodeURIComponent(u.name)}`,
        { enabled: !u.enabled },
        quiet,
      )
      await client.invalidateQueries({ queryKey: ['admin', 'routing'] })
    } catch (caught) {
      setError(messageFor(caught))
    }
  }

  return (
    <div className="space-y-2">
      {error && (
        <Alert variant="destructive" role="alert">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      <ul className="divide-y" aria-label="Upstreams">
        {upstreams.map((u) => {
          const health = healthLabel(u)
          return (
            <li key={u.name} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <div>
                <p className="font-medium">{u.name}</p>
                <p className="text-sm text-muted-foreground">
                  {TYPE_LABELS[u.type] ?? u.type}
                  {u.type === 'cloud_claude' && ` (${u.provider})`} · tier {u.tier} · key{' '}
                  {u.credential ?? 'none'}
                </p>
                {u.type === 'other_provider' && (
                  <p className="text-sm">
                    Capability test:{' '}
                    {u.capability?.counts
                      ? 'passed'
                      : u.capability
                        ? u.capability.passed
                          ? 'passed for an older setup: run it again'
                          : 'failed'
                        : 'not run yet'}
                  </p>
                )}
              </div>
              <div className="flex items-center gap-2">
                <Badge variant={health.variant}>{health.text}</Badge>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    void toggle(u)
                  }}
                >
                  {u.enabled ? 'Disable' : 'Enable'}
                </Button>
              </div>
            </li>
          )
        })}
      </ul>
    </div>
  )
}

function AddUpstream() {
  const client = useQueryClient()
  const ids = useId()
  const [name, setName] = useState('')
  const [type, setType] = useState('anthropic_api')
  const [baseUrl, setBaseUrl] = useState('')
  const [credential, setCredential] = useState('')
  const [tier, setTier] = useState('1')
  const [provider, setProvider] = useState('bedrock')
  const [region, setRegion] = useState('')
  const [project, setProject] = useState('')
  const [servedModel, setServedModel] = useState('')
  const [fields, setFields] = useState<Readonly<Record<string, string>>>({})
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const credentials = useQuery({
    queryKey: ['admin', 'credentials'],
    queryFn: () => getJson<Credential[]>('/api/admin/credentials'),
  })
  const usable = (credentials.data ?? []).filter((c) => c.kind === CREDENTIAL_KIND[type])

  async function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    setFields({})
    setSaved(null)
    const settings: Record<string, string> = {}
    if (type === 'cloud_claude') {
      settings.provider = provider
      settings.region = region.trim()
      if (provider === 'vertex') settings.project = project.trim()
    }
    if (type === 'other_provider') settings.provider = 'openai'
    try {
      const created = await sendJson<Upstream>(
        client,
        'POST',
        `${BASE}/upstreams`,
        {
          name: name.trim(),
          type,
          base_url: baseUrl.trim(),
          credential: credential || null,
          tier: Number(tier) || 1,
          model_map: servedModel.trim() ? { '*': servedModel.trim() } : {},
          settings,
        },
        quiet,
      )
      setSaved(created.name)
      setName('')
      await client.invalidateQueries({ queryKey: ['admin', 'routing'] })
    } catch (caught) {
      if (caught instanceof ApiError && Object.keys(caught.fields).length > 0) {
        setFields(caught.fields)
      } else {
        setError(messageFor(caught))
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <form
      onSubmit={(e) => void submit(e)}
      className="space-y-3 border-t pt-3"
      aria-labelledby={`${ids}-title`}
      noValidate
    >
      <h3 id={`${ids}-title`} className="font-medium">
        Add an upstream
      </h3>
      {saved && (
        <Alert>
          <AlertDescription>Added {saved}. Gateways pick it up within seconds.</AlertDescription>
        </Alert>
      )}
      {error && (
        <Alert variant="destructive" role="alert">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      <FormField
        label="Name"
        description="A short id, for example bedrock-1."
        error={fields.name}
        required
      >
        <Input
          value={name}
          autoComplete="off"
          onChange={(e) => {
            setName(e.target.value)
          }}
        />
      </FormField>
      <FormField label="Kind" error={fields.type} required>
        <select
          className={inputClasses + ' h-10'}
          value={type}
          onChange={(e) => {
            setType(e.target.value)
            setCredential('')
          }}
        >
          {Object.entries(TYPE_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </FormField>
      {type === 'cloud_claude' && (
        <>
          <FormField label="Cloud" error={fields.settings}>
            <select
              className={inputClasses + ' h-10'}
              value={provider}
              onChange={(e) => {
                setProvider(e.target.value)
              }}
            >
              <option value="bedrock">Amazon Bedrock</option>
              <option value="vertex">Google Vertex AI</option>
            </select>
          </FormField>
          <FormField label="Region" description="For example us-east-1 or us-east5." required>
            <Input
              value={region}
              onChange={(e) => {
                setRegion(e.target.value)
              }}
            />
          </FormField>
          {provider === 'vertex' && (
            <FormField label="Google Cloud project" required>
              <Input
                value={project}
                onChange={(e) => {
                  setProject(e.target.value)
                }}
              />
            </FormField>
          )}
        </>
      )}
      <FormField
        label="Address"
        description="The provider's API address, starting with https://."
        error={fields.base_url}
        required
      >
        <Input
          value={baseUrl}
          inputMode="url"
          onChange={(e) => {
            setBaseUrl(e.target.value)
          }}
        />
      </FormField>
      <FormField
        label="Key"
        description="Pick a stored key. Add keys in the AI provider keys panel first."
        error={fields.credential}
      >
        <select
          className={inputClasses + ' h-10'}
          value={credential}
          onChange={(e) => {
            setCredential(e.target.value)
          }}
        >
          <option value="">Choose a key</option>
          {usable.map((c) => (
            <option key={c.id} value={c.name}>
              {c.name}
            </option>
          ))}
        </select>
      </FormField>
      {type !== 'anthropic_api' && (
        <FormField
          label="Model it serves"
          description="The provider's model id used for every request, for example us.anthropic.claude-sonnet-4-5-20250929-v1:0."
          error={fields.models}
        >
          <Input
            value={servedModel}
            onChange={(e) => {
              setServedModel(e.target.value)
            }}
          />
        </FormField>
      )}
      <FormField
        label="Tier"
        description="1 serves first; higher tiers are fallbacks."
        error={fields.tier}
      >
        <Input
          type="number"
          min={1}
          value={tier}
          onChange={(e) => {
            setTier(e.target.value)
          }}
        />
      </FormField>
      <Button type="submit" disabled={busy}>
        {busy ? 'Adding…' : 'Add upstream'}
      </Button>
    </form>
  )
}

function AiRouting() {
  const user = useCurrentUser()
  const isAdmin = Boolean(user) && hasAnyRole(user, ['admin'])
  const { status, event } = useConsoleEvent()
  const upstreams = useQuery({
    queryKey: UPSTREAMS_KEY,
    queryFn: () => getJson<Upstream[]>(`${BASE}/upstreams`),
    enabled: isAdmin,
  })

  if (status !== 'ready' || !event) {
    return <p className="text-sm text-muted-foreground">Pick an event to see its AI routing.</p>
  }
  return (
    <div className="space-y-6">
      <section aria-labelledby="ai-routing-requests" className="space-y-2">
        <h3 id="ai-routing-requests" className="font-medium">
          Which upstream served each request
        </h3>
        <RequestLog eventId={event.id} />
      </section>
      <section aria-labelledby="ai-routing-policy" className="space-y-2">
        <h3 id="ai-routing-policy" className="font-medium">
          Routing for {event.name}
        </h3>
        <EventRouting eventId={event.id} isAdmin={isAdmin} />
      </section>
      {isAdmin && (
        <section aria-labelledby="ai-routing-upstreams" className="space-y-2">
          <h3 id="ai-routing-upstreams" className="font-medium">
            Upstreams
          </h3>
          {upstreams.isError && (
            <Alert variant="destructive" role="alert">
              <AlertDescription>{messageFor(upstreams.error)}</AlertDescription>
            </Alert>
          )}
          {upstreams.data && <UpstreamList upstreams={upstreams.data} />}
          <AddUpstream />
        </section>
      )}
    </div>
  )
}

export const panel: ConsolePanel = {
  id: 'ai-routing',
  title: 'AI upstreams and routing',
  order: 95,
  Component: AiRouting,
}
