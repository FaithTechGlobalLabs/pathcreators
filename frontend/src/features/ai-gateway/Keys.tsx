import { useQuery, useQueryClient } from '@tanstack/react-query'
import { KeyRound } from 'lucide-react'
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

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        Keys the AI gateway uses to reach AI providers. They never leave the server: builders only
        get their own sign-in token. To change a key, rotate it; to stop using one, retire it.
      </p>
      {credentials.isPending && <p role="status">Loading keys…</p>}
      {credentials.isError && (
        <Alert variant="destructive" role="alert">
          <AlertDescription>{messageFor(credentials.error)}</AlertDescription>
        </Alert>
      )}
      {credentials.data?.length === 0 && (
        <EmptyState
          icon={<KeyRound />}
          title="No keys yet"
          description="Add the first Anthropic API key below so builders can use Claude."
        />
      )}
      {credentials.data && credentials.data.length > 0 && (
        <ul className="divide-y rounded-md border" aria-label="Stored keys">
          {credentials.data.map((c) => {
            const users = usedBy(c.name)
            return (
              <li
                key={c.id}
                className="flex flex-wrap items-center justify-between gap-3 px-3 py-2"
              >
                <div>
                  <p className="font-medium">{c.name}</p>
                  <p className="text-sm text-muted-foreground">
                    {KIND_LABELS[c.kind] ?? c.kind} · version {c.version} ·{' '}
                    {c.rotated_at
                      ? `rotated ${formatDateTime(c.rotated_at)}`
                      : `added ${formatDateTime(c.created_at)}`}
                  </p>
                  <p className="text-sm">
                    {users.length > 0 ? `Used by ${users.join(', ')}` : 'Not used by an upstream'}
                    {c.description && ` · ${c.description}`}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {c.retired_at ? (
                    <>
                      <Badge variant="secondary">Retired</Badge>
                      <ConfirmButton
                        describeError={messageFor}
                        label="Restore"
                        accessibleLabel={`Restore key ${c.name}`}
                        title={`Restore ${c.name}?`}
                        description="Upstreams can use it again. Rotate it first if the provider revoked it."
                        confirmLabel="Restore"
                        pendingLabel="Restoring…"
                        onConfirm={() => keyAction(c, 'restore')}
                      />
                    </>
                  ) : (
                    <>
                      <RotateKey credential={c} usedBy={users} />
                      <ConfirmButton
                        describeError={messageFor}
                        label="Retire"
                        accessibleLabel={`Retire key ${c.name}`}
                        variant="destructive"
                        destructive
                        title={`Retire ${c.name}?`}
                        description={
                          enabledUsers(c.name).length > 0
                            ? `It is used by ${enabledUsers(c.name).join(', ')}. Disable those upstreams or give them another key first.`
                            : 'The gateway never uses it again until you restore it. Revoke it at the provider too.'
                        }
                        confirmLabel="Retire"
                        pendingLabel="Retiring…"
                        canConfirm={enabledUsers(c.name).length === 0}
                        onConfirm={() => keyAction(c, 'retire')}
                      />
                    </>
                  )}
                </div>
              </li>
            )
          })}
        </ul>
      )}
      <AddKey />
    </div>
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
    <form
      onSubmit={review}
      className="space-y-3 border-t pt-4"
      aria-labelledby="add-key-title"
      noValidate
    >
      <h3 id="add-key-title" className="font-medium">
        Add a key
      </h3>
      {saved && (
        <Alert>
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
      <div className="grid gap-3 md:grid-cols-2">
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
      <Button type="submit">Save key</Button>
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
