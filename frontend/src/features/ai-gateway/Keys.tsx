import { useQuery, useQueryClient } from '@tanstack/react-query'
import { KeyRound } from 'lucide-react'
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
  KEYS,
  KIND_LABELS,
  ROUTING,
  formatDateTime,
  getJson,
  messageFor,
  otherFieldErrors,
  quiet,
  refreshAll,
  type Credential,
  type Upstream,
} from './api'

/**
 * Keys (E06.S2 store, E12.S4 screens, NFR-01): write-only. Admins add a key or rotate one;
 * nobody can read a key back, here or through the API. Values are cleared from the page as
 * soon as they are sent and never kept in the query cache.
 */
export function Keys() {
  const credentials = useQuery({
    queryKey: KEYS.credentials,
    queryFn: () => getJson<Credential[]>(CREDENTIALS),
  })
  const upstreams = useQuery({
    queryKey: KEYS.upstreams,
    queryFn: () => getJson<Upstream[]>(`${ROUTING}/upstreams`),
  })
  const client = useQueryClient()
  const menu = useMenuDialog<'rotate' | 'retire' | 'restore'>()
  const { dialog } = menu
  const usedBy = (name: string) =>
    (upstreams.data ?? []).filter((u) => u.credential === name).map((u) => u.name)
  const enabledUsers = (name: string) =>
    (upstreams.data ?? []).filter((u) => u.credential === name && u.enabled).map((u) => u.name)
  async function keyAction(credential: Credential, action: 'retire' | 'restore') {
    await sendJson<Credential>(
      client,
      'POST',
      `${CREDENTIALS}/${encodeURIComponent(credential.id)}/${action}`,
      {},
      quiet,
    )
    await refreshAll(client)
  }
  const show = (kind: 'rotate' | 'retire' | 'restore', c: Credential) => {
    menu.show(kind, c.id)
  }
  const close = menu.onOpenChange
  const open = credentials.data?.find((c) => c.id === dialog?.id)

  return (
    <>
      <TabToolbar
        action={
          <AddSheet
            label="Add key"
            title="Add a key"
            description="It is stored encrypted. Nobody can read it back, here or through the API."
          >
            <AddKey />
          </AddSheet>
        }
      >
        Keys the AI gateway uses to reach AI providers. They never leave the server: builders only
        get their own sign-in token. To change a key, rotate it; to stop using one, retire it.
      </TabToolbar>
      {credentials.isPending && <TableSkeleton label="Loading keys" />}
      {credentials.isError && (
        <Alert variant="destructive" role="alert" icon>
          <AlertDescription>{messageFor(credentials.error)}</AlertDescription>
        </Alert>
      )}
      {credentials.data && (
        <DataTable
          label="Stored keys"
          data={credentials.data}
          getRowId={(c) => c.id}
          getRowLabel={(c) => c.name}
          columns={[
            {
              id: 'name',
              header: 'Key',
              rowHeader: true,
              sortValue: (c) => c.name,
              cell: (c) => (
                <span className="grid gap-0.5">
                  <span className="font-medium">{c.name}</span>
                  {c.description && (
                    <span className="text-xs font-normal text-muted-foreground">
                      {c.description}
                    </span>
                  )}
                </span>
              ),
            },
            {
              id: 'status',
              header: 'Status',
              sortValue: (c) => (c.retired_at ? 1 : 0),
              cell: (c) =>
                c.retired_at ? (
                  <LiveStatus status="idle">Retired</LiveStatus>
                ) : (
                  <LiveStatus status="success">In use</LiveStatus>
                ),
            },
            {
              id: 'kind',
              header: 'Kind',
              sortValue: (c) => c.kind,
              cell: (c) => KIND_LABELS[c.kind] ?? c.kind,
              hideOnPhone: true,
            },
            {
              id: 'version',
              header: 'Version',
              numeric: true,
              sortValue: (c) => c.version,
              cell: (c) => c.version,
            },
            {
              id: 'used',
              header: 'Used by',
              cell: (c) => {
                const users = usedBy(c.name)
                return users.length > 0 ? (
                  `Used by ${users.join(', ')}`
                ) : (
                  <span className="text-muted-foreground">Not used by an upstream</span>
                )
              },
            },
            {
              id: 'changed',
              header: 'Last change',
              sortValue: (c) => c.rotated_at ?? c.created_at,
              cell: (c) =>
                c.rotated_at
                  ? `Rotated ${formatDateTime(c.rotated_at)}`
                  : `Added ${formatDateTime(c.created_at)}`,
              hideOnPhone: true,
            },
          ]}
          rowActions={(c) =>
            c.retired_at
              ? [
                  {
                    label: 'Restore…',
                    onSelect: () => {
                      show('restore', c)
                    },
                  },
                ]
              : [
                  {
                    label: 'Rotate key…',
                    onSelect: () => {
                      show('rotate', c)
                    },
                  },
                  {
                    label: 'Retire…',
                    destructive: true,
                    onSelect: () => {
                      show('retire', c)
                    },
                  },
                ]
          }
          empty={
            <EmptyState
              icon={<KeyRound />}
              headingLevel={3}
              title="No keys yet"
              description="Add the first Anthropic API key so builders can use Claude."
              className="border-0"
            />
          }
        />
      )}
      {open && (
        <>
          <RotateKey
            credential={open}
            usedBy={usedBy(open.name)}
            open={dialog?.kind === 'rotate'}
            onOpenChange={close}
          />
          <ConfirmDialog
            open={dialog?.kind === 'retire'}
            onOpenChange={close}
            describeError={messageFor}
            destructive
            title={`Retire ${open.name}?`}
            description={
              enabledUsers(open.name).length > 0
                ? `It is used by ${enabledUsers(open.name).join(', ')}. Disable those upstreams or give them another key first.`
                : 'The gateway never uses it again until you restore it. Revoke it at the provider too.'
            }
            confirmLabel="Retire"
            pendingLabel="Retiring…"
            canConfirm={enabledUsers(open.name).length === 0}
            onConfirm={() => keyAction(open, 'retire')}
          />
          <ConfirmDialog
            open={dialog?.kind === 'restore'}
            onOpenChange={close}
            describeError={messageFor}
            title={`Restore ${open.name}?`}
            description="Upstreams can use it again. Rotate it first if the provider revoked it."
            confirmLabel="Restore"
            pendingLabel="Restoring…"
            onConfirm={() => keyAction(open, 'restore')}
          />
        </>
      )}
    </>
  )
}

function AddKey() {
  const client = useQueryClient()
  const [name, setName] = useState('')
  const [kind, setKind] = useState('anthropic_api_key')
  const [description, setDescription] = useState('')
  const [value, setValue] = useState('')
  const [fields, setFields] = useState<Readonly<Record<string, string>>>({})
  const [saved, setSaved] = useState<string | null>(null)
  const [confirming, setConfirming] = useState(false)

  function review(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    setSaved(null)
    const missing: Record<string, string> = {}
    if (!name.trim()) missing.name = 'Give the key a short name, for example anthropic-key-2.'
    if (!value.trim()) missing.value = 'Paste the key.'
    setFields(missing)
    if (Object.keys(missing).length === 0) setConfirming(true)
  }

  async function save() {
    try {
      const created = await sendJson<Credential>(
        client,
        'POST',
        CREDENTIALS,
        { name: name.trim(), kind, description: description.trim(), value },
        quiet,
      )
      setValue('')
      setName('')
      setDescription('')
      setSaved(created.name)
      await refreshAll(client)
    } catch (caught) {
      // Mark the fields, and keep the dialog open with the message: nothing is lost.
      if (caught instanceof ApiError) setFields(caught.fields)
      throw caught
    }
  }

  return (
    <form onSubmit={review} className="grid gap-4" aria-label="Add a key" noValidate>
      {saved && (
        <Alert variant="success" icon>
          <AlertDescription>
            Saved {saved}. It is stored encrypted and can&apos;t be shown again. Pick it when you
            add an upstream.
          </AlertDescription>
        </Alert>
      )}
      {otherFieldErrors(fields, ['name', 'kind', 'description', 'value']).map((message) => (
        <Alert key={message} variant="destructive" role="alert">
          <AlertDescription>{message}</AlertDescription>
        </Alert>
      ))}
      <div className="grid gap-4">
        <FormField
          label="Name"
          description="A short id, for example anthropic-key-2."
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
        <FormField label="What it is for" error={fields.kind} required>
          <select
            className={inputClasses + ' h-10'}
            value={kind}
            onChange={(e) => {
              setKind(e.target.value)
            }}
          >
            {Object.entries(KIND_LABELS).map(([k, label]) => (
              <option key={k} value={k}>
                {label}
              </option>
            ))}
          </select>
        </FormField>
        <FormField
          label="Note"
          description="Optional. Where the key comes from. Never paste the key here."
          error={fields.description}
        >
          <Input
            value={description}
            onChange={(e) => {
              setDescription(e.target.value)
            }}
          />
        </FormField>
        <FormField
          label="Secret value"
          description="After saving, nobody can see it again, not even admins."
          error={fields.value}
          required
        >
          <Input
            type="password"
            autoComplete="new-password"
            spellCheck={false}
            value={value}
            onChange={(e) => {
              setValue(e.target.value)
            }}
          />
        </FormField>
      </div>
      <div>
        <Button type="submit">Save key</Button>
      </div>
      <ConfirmDialog
        describeError={messageFor}
        open={confirming}
        onOpenChange={setConfirming}
        title={`Save ${name.trim() || 'this key'}?`}
        description={`It is stored encrypted as a ${KIND_LABELS[kind] ?? kind} key. Nobody can read it back.`}
        confirmLabel="Save key"
        pendingLabel="Saving…"
        onConfirm={save}
      />
    </form>
  )
}
