import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Server } from 'lucide-react'
import { useState, type SubmitEvent } from 'react'

import { ApiError, sendJson } from '../../app/auth/session'
import { Alert, AlertDescription } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { EmptyState } from '../../components/ui/empty-state'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { inputClasses } from '../../components/ui/styles'
import { ConfirmButton, ConfirmDialog } from '../../components/ui/confirm-dialog'
import { RotateKey } from './RotateKey'
import {
  CREDENTIALS,
  CREDENTIAL_KIND,
  KEYS,
  ROUTING,
  TYPE_LABELS,
  getJson,
  healthLabel,
  messageFor,
  otherFieldErrors,
  quiet,
  refreshAll,
  splitList,
  type Credential,
  type Upstream,
} from './api'

/**
 * The upstream pool (GW-12, GW-14, E12.S4): every upstream with its status and health, its
 * key and the key's version. Admins add, edit, disable, enable and remove upstreams, and
 * rotate an upstream's key, each after a confirmation. Gateways apply a change within about a
 * second (the routing version).
 */
export function UpstreamPool() {
  const upstreams = useQuery({
    queryKey: KEYS.upstreams,
    queryFn: () => getJson<Upstream[]>(`${ROUTING}/upstreams`),
  })
  const credentials = useQuery({
    queryKey: KEYS.credentials,
    queryFn: () => getJson<Credential[]>(CREDENTIALS),
  })
  const byName = new Map((credentials.data ?? []).map((c) => [c.name, c]))

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        Where Claude requests go. Several keys of the same kind share the load; higher tiers take
        over when the first ones fail. Each event&apos;s routing is set in the console.
      </p>
      {upstreams.isPending && <p role="status">Loading upstreams…</p>}
      {upstreams.isError && (
        <Alert variant="destructive" role="alert">
          <AlertDescription>{messageFor(upstreams.error)}</AlertDescription>
        </Alert>
      )}
      {upstreams.data?.length === 0 && (
        <EmptyState
          icon={<Server />}
          title="No upstreams yet"
          description="Add a key under Keys, then add the first upstream below."
        />
      )}
      {upstreams.data && upstreams.data.length > 0 && (
        <ul className="divide-y rounded-md border" aria-label="Upstreams">
          {upstreams.data.map((u) => (
            <UpstreamRow
              key={u.name}
              upstream={u}
              credential={u.credential ? byName.get(u.credential) : undefined}
              credentials={credentials.data ?? []}
              usedBy={upstreams.data
                .filter((o) => o.credential && o.credential === u.credential)
                .map((o) => o.name)}
            />
          ))}
        </ul>
      )}
      <AddUpstream credentials={credentials.data ?? []} />
    </div>
  )
}

function capabilityText(u: Upstream): string {
  if (u.capability?.counts) return 'Capability test passed'
  if (u.capability?.passed) return 'Capability test passed for an older setup: run it again'
  if (u.capability) return 'Capability test failed'
  return 'Capability test not run yet'
}

function UpstreamRow({
  upstream: u,
  credential,
  credentials,
  usedBy,
}: {
  upstream: Upstream
  credential: Credential | undefined
  credentials: Credential[]
  usedBy: string[]
}) {
  const client = useQueryClient()
  const health = healthLabel({ enabled: u.enabled, state: u.health?.state })
  const served = u.model_map['*']
  const patch = async (body: Record<string, unknown>) => {
    await sendJson<Upstream>(
      client,
      'PATCH',
      `${ROUTING}/upstreams/${encodeURIComponent(u.name)}`,
      body,
      quiet,
    )
    await refreshAll(client)
  }

  return (
    <li className="space-y-2 px-3 py-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="font-medium">{u.name}</p>
          <p className="text-sm text-muted-foreground">
            {TYPE_LABELS[u.type] ?? u.type}
            {u.type !== 'anthropic_api' && ` (${u.provider})`} · tier {u.tier}
          </p>
          <p className="text-sm break-all text-muted-foreground">{u.base_url}</p>
          <p className="text-sm">
            Key: {u.credential ?? 'none'}
            {credential && ` (version ${String(credential.version)})`}
            {served && ` · serves ${served}`}
            {u.models.length > 0 && ` · offers ${u.models.join(', ')}`}
          </p>
          {u.type === 'other_provider' && <p className="text-sm">{capabilityText(u)}</p>}
          {u.health && u.health.last_error && u.health.state !== 'closed' && (
            <p className="text-sm text-muted-foreground">Last error: {u.health.last_error}</p>
          )}
        </div>
        <Badge variant={health.variant}>{health.text}</Badge>
      </div>
      <div className="flex flex-wrap gap-2">
        <EditUpstream upstream={u} credentials={credentials} onSave={patch} />
        <ConfirmButton
          describeError={messageFor}
          label={u.enabled ? 'Disable' : 'Enable'}
          accessibleLabel={`${u.enabled ? 'Disable' : 'Enable'} ${u.name}`}
          title={u.enabled ? `Disable ${u.name}?` : `Enable ${u.name}?`}
          description={
            u.enabled
              ? 'The gateway stops sending requests to it within seconds. Requests go to the other upstreams of each event.'
              : 'The gateway starts sending requests to it within seconds, for events whose routing includes it.'
          }
          confirmLabel={u.enabled ? 'Disable' : 'Enable'}
          pendingLabel="Saving…"
          onConfirm={() => patch({ enabled: !u.enabled })}
        />
        {credential && <RotateKey credential={credential} usedBy={usedBy} />}
        <ConfirmButton
          describeError={messageFor}
          label="Remove"
          accessibleLabel={`Remove ${u.name}`}
          variant="destructive"
          destructive
          title={`Remove ${u.name}?`}
          description="It is taken out of every event's routing. Its usage history stays. Its key stays stored."
          confirmLabel="Remove"
          pendingLabel="Removing…"
          onConfirm={async () => {
            await sendJson<unknown>(
              client,
              'DELETE',
              `${ROUTING}/upstreams/${encodeURIComponent(u.name)}`,
              undefined,
              quiet,
            ).catch((error: unknown) => {
              if (error instanceof SyntaxError) return null // 204: removed, nothing to read
              throw error
            })
            await refreshAll(client)
          }}
        />
      </div>
    </li>
  )
}

interface Draft {
  baseUrl: string
  credential: string
  tier: string
  servedModel: string
  models: string
  region: string
  project: string
}

function draftOf(u: Upstream): Draft {
  return {
    baseUrl: u.base_url,
    credential: u.credential ?? '',
    tier: String(u.tier),
    servedModel: u.model_map['*'] ?? '',
    models: u.models.join(', '),
    region: u.settings.region ?? '',
    project: u.settings.project ?? '',
  }
}

function EditUpstream({
  upstream: u,
  credentials,
  onSave,
}: {
  upstream: Upstream
  credentials: Credential[]
  onSave: (body: Record<string, unknown>) => Promise<void>
}) {
  const [draft, setDraft] = useState<Draft>(() => draftOf(u))
  const usable = credentials.filter((c) => c.kind === CREDENTIAL_KIND[u.type])
  const set = (key: keyof Draft) => (value: string) => {
    setDraft({ ...draft, [key]: value })
  }

  return (
    <ConfirmButton
      describeError={messageFor}
      label="Edit"
      accessibleLabel={`Edit ${u.name}`}
      title={`Edit ${u.name}`}
      description="Gateways use the new settings within seconds. Changing an other provider means running its capability test again."
      confirmLabel="Save changes"
      pendingLabel="Saving…"
      onClose={() => {
        setDraft(draftOf(u))
      }}
      onConfirm={() => {
        const body: Record<string, unknown> = {
          base_url: draft.baseUrl.trim(),
          credential: draft.credential || null,
          tier: Number(draft.tier) || 1,
          models: splitList(draft.models),
        }
        if (u.type !== 'anthropic_api') {
          const rest = Object.fromEntries(
            Object.entries(u.model_map).filter(([requested]) => requested !== '*'),
          )
          body.model_map = draft.servedModel.trim()
            ? { ...rest, '*': draft.servedModel.trim() }
            : rest
        }
        if (u.type === 'cloud_claude') {
          body.settings = {
            ...u.settings,
            region: draft.region.trim(),
            ...(u.provider === 'vertex' ? { project: draft.project.trim() } : {}),
          }
        }
        return onSave(body)
      }}
    >
      <div className="grid max-h-[50vh] gap-3 overflow-y-auto p-1">
        <FormField label="Address" description="The provider's API address." required>
          <Input
            value={draft.baseUrl}
            inputMode="url"
            onChange={(e) => {
              set('baseUrl')(e.target.value)
            }}
          />
        </FormField>
        <FormField label="Key" description="Pick a stored key of the right kind.">
          <select
            className={inputClasses + ' h-10'}
            value={draft.credential}
            onChange={(e) => {
              set('credential')(e.target.value)
            }}
          >
            <option value="">No key</option>
            {usable.map((c) => (
              <option key={c.id} value={c.name}>
                {c.name}
              </option>
            ))}
          </select>
        </FormField>
        <FormField label="Tier" description="1 serves first; higher tiers are fallbacks.">
          <Input
            type="number"
            min={1}
            value={draft.tier}
            onChange={(e) => {
              set('tier')(e.target.value)
            }}
          />
        </FormField>
        <FormField
          label="Models it offers"
          description="Comma-separated patterns, for example claude-sonnet-*. Empty: every model."
        >
          <Input
            value={draft.models}
            onChange={(e) => {
              set('models')(e.target.value)
            }}
          />
        </FormField>
        {u.type !== 'anthropic_api' && (
          <FormField label="Model it serves" description="The provider's model id for requests.">
            <Input
              value={draft.servedModel}
              onChange={(e) => {
                set('servedModel')(e.target.value)
              }}
            />
          </FormField>
        )}
        {u.type === 'cloud_claude' && (
          <FormField label="Region" required>
            <Input
              value={draft.region}
              onChange={(e) => {
                set('region')(e.target.value)
              }}
            />
          </FormField>
        )}
        {u.type === 'cloud_claude' && u.provider === 'vertex' && (
          <FormField label="Google Cloud project" required>
            <Input
              value={draft.project}
              onChange={(e) => {
                set('project')(e.target.value)
              }}
            />
          </FormField>
        )}
      </div>
    </ConfirmButton>
  )
}

function AddUpstream({ credentials }: { credentials: Credential[] }) {
  const client = useQueryClient()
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
  const [saved, setSaved] = useState<string | null>(null)
  const [confirming, setConfirming] = useState(false)
  const usable = credentials.filter((c) => c.kind === CREDENTIAL_KIND[type])

  function review(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    setSaved(null)
    const missing: Record<string, string> = {}
    if (!name.trim()) missing.name = 'Give the upstream a short name, for example bedrock-1.'
    if (!baseUrl.trim()) missing.base_url = "Enter the provider's API address."
    setFields(missing)
    if (Object.keys(missing).length === 0) setConfirming(true)
  }

  async function save() {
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
        `${ROUTING}/upstreams`,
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
      await refreshAll(client)
    } catch (caught) {
      // Mark the fields, and keep the dialog open with the message: nothing is lost.
      if (caught instanceof ApiError) setFields(caught.fields)
      throw caught
    }
  }

  return (
    <form
      onSubmit={review}
      className="space-y-3 border-t pt-4"
      aria-labelledby="add-upstream-title"
      noValidate
    >
      <h3 id="add-upstream-title" className="font-medium">
        Add an upstream
      </h3>
      {saved && (
        <Alert>
          <AlertDescription>Added {saved}. Gateways pick it up within seconds.</AlertDescription>
        </Alert>
      )}
      {otherFieldErrors(fields, [
        'name',
        'type',
        'settings',
        'base_url',
        'credential',
        'models',
        'tier',
      ]).map((message) => (
        <Alert key={message} variant="destructive" role="alert">
          <AlertDescription>{message}</AlertDescription>
        </Alert>
      ))}
      <div className="grid gap-3 md:grid-cols-2">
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
          description="Pick a stored key. Add keys under Keys first."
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
            description="The provider's model id, for example us.anthropic.claude-sonnet-4-5-20250929-v1:0."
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
      </div>
      <Button type="submit">Add upstream</Button>
      <ConfirmDialog
        describeError={messageFor}
        open={confirming}
        onOpenChange={setConfirming}
        title={`Add ${name.trim() || 'this upstream'}?`}
        description={`${TYPE_LABELS[type] ?? type}, tier ${tier || '1'}, at ${baseUrl.trim()}. It serves events whose routing allows it, within seconds.`}
        confirmLabel="Add upstream"
        pendingLabel="Adding…"
        onConfirm={save}
      />
    </form>
  )
}
