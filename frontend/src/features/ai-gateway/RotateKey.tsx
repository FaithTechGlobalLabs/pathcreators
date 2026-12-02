import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import { sendJson } from '../../app/auth/session'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { ConfirmDialog } from '../../components/ui/confirm-dialog'
import { CREDENTIALS, messageFor, quiet, refreshAll, type Credential } from './api'

/**
 * Credential rotation, write-only (E12.S4, NFR-01). The admin pastes the new value; it goes
 * straight to the server and is cleared from the page, never shown again. The steps say how
 * to rotate without builders noticing: the gateways switch on the next request, and a request
 * already on its way with the old key is retried with the new one.
 */
export function RotateKey({
  credential,
  usedBy,
  open,
  onOpenChange,
}: {
  credential: Credential
  usedBy: string[]
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const client = useQueryClient()
  const [value, setValue] = useState('')

  return (
    <ConfirmDialog
      open={open}
      onOpenChange={onOpenChange}
      describeError={messageFor}
      title={`Rotate ${credential.name}`}
      description={
        usedBy.length > 0
          ? `Used by ${usedBy.join(', ')}. Builders keep working while you rotate.`
          : 'No upstream uses this key yet.'
      }
      confirmLabel="Rotate now"
      pendingLabel="Rotating…"
      canConfirm={value.trim().length > 0}
      onClose={() => {
        setValue('')
      }}
      onConfirm={async () => {
        await sendJson<Credential>(
          client,
          'POST',
          `${CREDENTIALS}/${encodeURIComponent(credential.id)}/rotate`,
          { value },
          quiet,
        )
        await refreshAll(client)
      }}
    >
      <ol className="list-decimal space-y-1 pl-5 text-sm">
        <li>Create a new key at the provider. Leave the old one active for now.</li>
        <li>Paste the new key below and choose Rotate now.</li>
        <li>
          The gateway uses the new key from the next request, within seconds. Requests already
          running finish normally.
        </li>
        <li>After a few minutes, revoke the old key at the provider.</li>
      </ol>
      <FormField
        label="New key"
        description={`Now version ${String(credential.version)}. After saving, nobody can see the key again.`}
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
    </ConfirmDialog>
  )
}
