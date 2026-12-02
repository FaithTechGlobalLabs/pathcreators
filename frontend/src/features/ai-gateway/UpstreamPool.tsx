import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Server } from 'lucide-react'
import { useState, type SubmitEvent } from 'react'

import { ApiError, sendJson } from '../../app/auth/session'
import { Alert, AlertDescription } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { DataTable } from '../../components/ui/data-table'
import { EmptyState } from '../../components/ui/empty-state'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { inputClasses } from '../../components/ui/styles'
import { ConfirmDialog } from '../../components/ui/confirm-dialog'
import { LiveStatus } from '../../components/ui/status-dot'
import { RotateKey } from './RotateKey'
import { useMenuDialog } from './_menu-dialog'
import { AddSheet, TableSkeleton, TabToolbar } from './_parts'
import {
  CREDENTIALS,
  CREDENTIAL_KIND,
  KEYS,
  ROUTING,
  TYPE_LABELS,
  getJson,
  healthLabel,
  healthStatus,
  messageFor,
  otherFieldErrors,
  quiet,
  refreshAll,
  splitList,
  type Credential,
  type Upstream,
} from './api'

/** What the address takes (#42): the API accepts http:// too, for local stand-ins. */
const ADDRESS_HINT =
  "The provider's API address, like https://api.anthropic.com. A real provider needs https://; http:// is only for a local test server."

/**
 * The upstream pool (GW-12, GW-14, E12.S4): every upstream with its status and health, its
 * key and the key's version. Admins add, edit, disable, enable and remove upstreams, and
 * rotate an upstream's key, each after a confirmation. Gateways apply a change within about a
 * second (the routing version).
 */
export function UpstreamPool() {
  const client = useQueryClient()
  const upstreams = useQuery({
    queryKey: KEYS.upstreams,
    queryFn: () => getJson<Upstream[]>(`${ROUTING}/upstreams`),
  })
  const credentials = useQuery({
    queryKey: KEYS.credentials,
    queryFn: () => getJson<Credential[]>(CREDENTIALS),
  })
  const byName = new Map((credentials.data ?? []).map((c) => [c.name, c]))
  const menu = useMenuDialog<DialogKind>()
  const { dialog } = menu
  const all = upstreams.data ?? []
  const open = all.find((u) => u.name === dialog?.id)
  const show = (kind: DialogKind, u: Upstream) => {
    menu.show(kind, u.name)
  }
  const close = menu.onOpenChange
  const patch = async (name: string, body: Record<string, unknown>) => {
    await sendJson<Upstream>(
      client,
      'PATCH',
      `${ROUTING}/upstreams/${encodeURIComponent(name)}`,
      body,
      quiet,
    )
    await refreshAll(client)
  }
  const usedBy = (u: Upstream) =>
    all.filter((o) => o.credential && o.credential === u.credential).map((o) => o.name)

  return (
    <>
      <TabToolbar
        action={
          <AddSheet
            label="Add upstream"
            title="Add an upstream"
            description="Gateways pick it up within seconds, for events whose routing allows it."
          >
            <AddUpstream credentials={credentials.data ?? []} />
          </AddSheet>
        }
      >
        Where Claude requests go. Several keys of the same kind share the load; higher tiers take
        over when the first ones fail. Each event&apos;s routing is set in the console.
      </TabToolbar>
      {upstreams.isPending && <TableSkeleton label="Loading upstreams" />}
      {upstreams.isError && (
        <Alert variant="destructive" role="alert" icon>
          <AlertDescription>{messageFor(upstreams.error)}</AlertDescription>
        </Alert>
      )}
      {upstreams.data && (
        <DataTable
          label="Upstreams"
          data={upstreams.data}
          getRowId={(u) => u.name}
          getRowLabel={(u) => u.name}
          initialSort={{ columnId: 'tier', direction: 'ascending' }}
          columns={[
            {
              id: 'name',
              header: 'Upstream',
              rowHeader: true,
              sortValue: (u) => u.name,
              cell: (u) => (
                <span className="grid gap-0.5">
                  <span className="font-medium">{u.name}</span>
                  <span className="text-xs font-normal break-all text-muted-foreground">
                    {u.base_url}
                  </span>
                </span>
              ),
            },
            {
              id: 'status',
              header: 'Status',
              sortValue: (u) => healthLabel({ enabled: u.enabled, state: u.health?.state }).text,
              cell: (u) => {
                const health = { enabled: u.enabled, state: u.health?.state }
                return (
                  <span className="grid gap-1">
                    <LiveStatus status={healthStatus(health)}>
                      {healthLabel(health).text}
                    </LiveStatus>
                    {u.health?.last_error && u.health.state !== 'closed' && (
                      <span className="text-xs text-muted-foreground">
                        Last error: {u.health.last_error}
                      </span>
                    )}
                  </span>
                )
              },
            },
            {
              id: 'kind',
              header: 'Kind',
              sortValue: (u) => u.type,
              cell: (u) => (
                <span className="grid gap-0.5">
                  <span>
                    {TYPE_LABELS[u.type] ?? u.type}
                    {u.type !== 'anthropic_api' && ` (${u.provider})`}
                  </span>
                  {u.type === 'other_provider' && (
                    <span className="text-xs text-muted-foreground">{capabilityText(u)}</span>
                  )}
                </span>
              ),
              hideOnPhone: true,
            },
            {
              id: 'tier',
              header: 'Tier',
              numeric: true,
              sortValue: (u) => u.tier,
              cell: (u) => u.tier,
            },
            {
              id: 'key',
              header: 'Key',
              sortValue: (u) => u.credential ?? '',
              cell: (u) => {
                const credential = u.credential ? byName.get(u.credential) : undefined
                return u.credential ? (
                  <span>
                    {u.credential}
                    {credential && (
                      <span className="text-muted-foreground">
                        {' '}
                        (version {String(credential.version)})
                      </span>
                    )}
                  </span>
                ) : (
                  <span className="text-muted-foreground">None</span>
                )
              },
            },
            {
              id: 'models',
              header: 'Models',
              cell: (u) => {
                const served = u.model_map['*']
                if (!served && u.models.length === 0) {
                  return <span className="text-muted-foreground">Every model</span>
                }
                return (
                  <span className="grid gap-0.5 text-xs">
                    {served && <span>Serves {served}</span>}
                    {u.models.length > 0 && <span>Offers {u.models.join(', ')}</span>}
                  </span>
                )
              },
              hideOnPhone: true,
              defaultHidden: false,
            },
          ]}
          rowActions={(u) => [
            {
              label: 'Edit…',
              onSelect: () => {
                show('edit', u)
              },
            },
            {
              label: u.enabled ? 'Disable…' : 'Enable…',
              onSelect: () => {
                show('toggle', u)
              },
            },
            ...(u.credential && byName.get(u.credential)
              ? [
                  {
                    label: 'Rotate key…',
                    onSelect: () => {
                      show('rotate', u)
                    },
                  },
                ]
              : []),
            {
              label: 'Remove…',
              destructive: true,
              onSelect: () => {
                show('remove', u)
              },
            },
          ]}
          empty={
            <EmptyState
              icon={<Server />}
              headingLevel={3}
              title="No upstreams yet"
              description="Add a key under Keys, then add the first upstream: builders can't use Claude until there is one."
              className="border-0"
            />
          }
        />
      )}
      {open && (
        <>
          <EditUpstream
            upstream={open}
            credentials={credentials.data ?? []}
            open={dialog?.kind === 'edit'}
            onOpenChange={close}
            onSave={(body) => patch(open.name, body)}
          />
          <ConfirmDialog
            open={dialog?.kind === 'toggle'}
            onOpenChange={close}
            describeError={messageFor}
            title={open.enabled ? `Disable ${open.name}?` : `Enable ${open.name}?`}
            description={
              open.enabled
                ? 'The gateway stops sending requests to it within seconds. Requests go to the other upstreams of each event.'
                : 'The gateway starts sending requests to it within seconds, for events whose routing includes it.'
            }
            confirmLabel={open.enabled ? 'Disable' : 'Enable'}
            pendingLabel="Saving…"
            destructive={open.enabled}
            onConfirm={() => patch(open.name, { enabled: !open.enabled })}
          />
          {open.credential && byName.get(open.credential) && (
            <RotateKey
              credential={byName.get(open.credential) as Credential}
              usedBy={usedBy(open)}
              open={dialog?.kind === 'rotate'}
              onOpenChange={close}
            />
          )}
          <ConfirmDialog
            open={dialog?.kind === 'remove'}
            onOpenChange={close}
            describeError={messageFor}
            destructive
            title={`Remove ${open.name}?`}
            description="It is taken out of every event's routing. Its usage history stays. Its key stays stored."
            impact={
              open.enabled
                ? `Requests it serves now move to the other upstreams of each event. If it is an event's only upstream, that event's builders lose AI on their next prompt.`
                : undefined
            }
            confirmText={open.name}
            confirmLabel="Remove"
            pendingLabel="Removing…"
            onConfirm={async () => {
              await sendJson<unknown>(
                client,
                'DELETE',
                `${ROUTING}/upstreams/${encodeURIComponent(open.name)}`,
                undefined,
                quiet,
              ).catch((error: unknown) => {
                if (error instanceof SyntaxError) return null // 204: removed, nothing to read
                throw error
              })
              await refreshAll(client)
            }}
          />
        </>
      )}
    </>
  )
}

type DialogKind = 'edit' | 'toggle' | 'rotate' | 'remove'

function capabilityText(u: Upstream): string {
  if (u.capability?.counts) return 'Capability test passed'
  if (u.capability?.passed) return 'Capability test passed for an older setup: run it again'
  if (u.capability) return 'Capability test failed'
  return 'Capability test not run yet'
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
  open,
  onOpenChange,
  onSave,
}: {
  upstream: Upstream
  credentials: Credential[]
  open: boolean
  onOpenChange: (open: boolean) => void
  onSave: (body: Record<string, unknown>) => Promise<void>
}) {
  const [draft, setDraft] = useState<Draft>(() => draftOf(u))
  const usable = credentials.filter((c) => c.kind === CREDENTIAL_KIND[u.type])
  const set = (key: keyof Draft) => (value: string) => {
    setDraft({ ...draft, [key]: value })
  }

  return (
    <ConfirmDialog
      open={open}
      onOpenChange={onOpenChange}
      describeError={messageFor}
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
        <FormField label="Address" description={ADDRESS_HINT} required>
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
    </ConfirmDialog>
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
    <form onSubmit={review} className="grid gap-4" aria-label="Add an upstream" noValidate>
      {saved && (
        <Alert variant="success" icon>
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
      <div className="grid gap-4">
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
        <FormField label="Address" description={ADDRESS_HINT} error={fields.base_url} required>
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
      <div>
        <Button type="submit">Add upstream</Button>
      </div>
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
