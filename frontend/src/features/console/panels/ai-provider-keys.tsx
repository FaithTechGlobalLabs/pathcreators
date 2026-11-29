import { useQuery, useQueryClient } from '@tanstack/react-query'
import { KeyRound } from 'lucide-react'
import { useId, useState, type SubmitEvent } from 'react'

import type { Schemas } from '../../../api/client'
import { hasAnyRole } from '../../../app/auth/roles'
import { ApiError, sendJson, useCurrentUser } from '../../../app/auth/session'
import { Alert, AlertDescription } from '../../../components/ui/alert'
import { Button } from '../../../components/ui/button'
import { EmptyState } from '../../../components/ui/empty-state'
import { FormField } from '../../../components/ui/form-field'
import { Input } from '../../../components/ui/input'
import { inputClasses } from '../../../components/ui/styles'
import type { ConsolePanel } from '../registry'

/**
 * AI provider keys (E06.S2.T1, NFR-01): the write-only screen for org credentials. Admins add
 * a key or replace one; nobody can read a key back, here or through the API. The value field
 * is cleared as soon as it is saved and never kept in React Query's cache.
 */

type Credential = Schemas['CredentialOut']

const URL = '/api/admin/credentials'
const QUERY_KEY = ['admin', 'credentials'] as const

const KINDS: { value: string; label: string }[] = [
  { value: 'anthropic_api_key', label: 'Anthropic API key (pool)' },
  { value: 'cloud_credential', label: 'Claude through a cloud provider' },
  { value: 'provider_api_key', label: 'Another AI provider' },
  { value: 'mobbin_api_key', label: 'Mobbin (design inspiration)' },
  { value: 'other', label: 'Other' },
]

function kindLabel(kind: string): string {
  return KINDS.find((k) => k.value === kind)?.label ?? kind
}

const MESSAGES: Record<string, string> = {
  credential_store_unavailable:
    "Keys can't be stored on this server yet: its master key is missing. Ask the platform team.",
  credential_name_taken:
    'A key with this name already exists. Replace it below, or pick a new name.',
  forbidden: 'Only FaithTech admins can manage AI provider keys.',
  not_signed_in: 'Your session has ended. Sign in again, then try once more.',
  not_found: 'That key no longer exists. Reload the page.',
}

function messageFor(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === 'invalid_credential') return error.message
    return MESSAGES[error.code] ?? "This didn't work, and it's on our side. Try again in a minute."
  }
  return "We couldn't reach PathCreators. Check your internet connection, then try again."
}

async function fetchCredentials(): Promise<Credential[]> {
  const response = await fetch(URL, {
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) {
    let code = `http_${String(response.status)}`
    try {
      const body = (await response.json()) as { detail?: { code?: string } }
      code = body.detail?.code ?? code
    } catch {
      // Not JSON: keep the status.
    }
    throw new ApiError(response.status, code, code, {})
  }
  return (await response.json()) as Credential[]
}

function formatDate(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

function ReplaceKey({ credential, onDone }: { credential: Credential; onDone: () => void }) {
  const client = useQueryClient()
  const [value, setValue] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await sendJson<Credential>(
        client,
        'POST',
        `${URL}/${encodeURIComponent(credential.id)}/rotate`,
        { value },
        { updateSession: false },
      )
      setValue('')
      await client.invalidateQueries({ queryKey: QUERY_KEY })
      onDone()
    } catch (caught) {
      setError(messageFor(caught))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={(e) => void submit(e)} className="mt-2 space-y-2" noValidate>
      <FormField
        label={`New value for ${credential.name}`}
        description="The old value stops being used within a minute."
        error={error ?? undefined}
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
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={busy || value.trim() === ''}>
          {busy ? 'Saving…' : 'Save new value'}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onDone}>
          Cancel
        </Button>
      </div>
    </form>
  )
}

function AddKey() {
  const client = useQueryClient()
  const ids = useId()
  const [name, setName] = useState('')
  const [kind, setKind] = useState('anthropic_api_key')
  const [description, setDescription] = useState('')
  const [value, setValue] = useState('')
  const [fields, setFields] = useState<Readonly<Record<string, string>>>({})
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    setFields({})
    setSaved(null)
    try {
      const created = await sendJson<Credential>(
        client,
        'POST',
        URL,
        { name: name.trim(), kind, description: description.trim(), value },
        { updateSession: false },
      )
      setValue('')
      setName('')
      setDescription('')
      setSaved(created.name)
      await client.invalidateQueries({ queryKey: QUERY_KEY })
    } catch (caught) {
      setValue('')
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
        Add a key
      </h3>
      {saved && (
        <Alert>
          <AlertDescription>
            Saved {saved}. It is stored encrypted and can&apos;t be shown again.
          </AlertDescription>
        </Alert>
      )}
      {error && (
        <Alert variant="destructive" role="alert">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      <FormField
        label="Name"
        description="A short id, for example anthropic-key-1."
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
          {KINDS.map((k) => (
            <option key={k.value} value={k.value}>
              {k.label}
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
        description="Paste the key. After saving, nobody can see it again, not even admins."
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
      <Button type="submit" disabled={busy}>
        {busy ? 'Saving…' : 'Save key'}
      </Button>
    </form>
  )
}

function AiProviderKeys() {
  const user = useCurrentUser()
  // Admins only: hasAnyRole lets admins through every check, and nobody else.
  const isAdmin = Boolean(user) && hasAnyRole(user, ['admin'])
  const credentials = useQuery({
    queryKey: QUERY_KEY,
    queryFn: fetchCredentials,
    enabled: isAdmin,
  })
  const [replacing, setReplacing] = useState<string | null>(null)

  if (!isAdmin) {
    return (
      <p className="text-sm text-muted-foreground">
        Only FaithTech admins can see and change AI provider keys.
      </p>
    )
  }

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        Keys the AI gateway uses to reach AI providers. They never leave the server: builders only
        get their own sign-in token.
      </p>
      {credentials.isPending && <p className="text-sm">Loading keys…</p>}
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
        <ul className="divide-y" aria-label="Stored keys">
          {credentials.data.map((c) => (
            <li key={c.id} className="py-2">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <div>
                  <p className="font-medium">{c.name}</p>
                  <p className="text-sm text-muted-foreground">
                    {kindLabel(c.kind)} · version {c.version} · changed{' '}
                    {formatDate(c.rotated_at ?? c.created_at)}
                  </p>
                  {c.description && <p className="text-sm">{c.description}</p>}
                </div>
                {replacing !== c.id && (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      setReplacing(c.id)
                    }}
                  >
                    Replace value
                  </Button>
                )}
              </div>
              {replacing === c.id && (
                <ReplaceKey
                  credential={c}
                  onDone={() => {
                    setReplacing(null)
                  }}
                />
              )}
            </li>
          ))}
        </ul>
      )}
      <AddKey />
    </div>
  )
}

export const panel: ConsolePanel = {
  id: 'ai-provider-keys',
  title: 'AI provider keys',
  order: 90,
  Component: AiProviderKeys,
}
