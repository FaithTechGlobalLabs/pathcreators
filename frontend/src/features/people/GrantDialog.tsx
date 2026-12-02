import { useQueryClient } from '@tanstack/react-query'
import { useState, type SyntheticEvent } from 'react'

import { ApiError } from '../../app/auth/session'
import { Alert } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { Checkbox } from '../../components/ui/checkbox'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '../../components/ui/dialog'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { Select } from '../../components/ui/select'
import { toast } from '../../components/ui/toast'
import { useEvents } from '../events/api'
import { grantRole, messageFor, ROLE_LABELS, type GrantableRole } from './api'

const EVERY_EVENT = 'every'

/**
 * "Give someone a role": an email address (they needn't have signed in yet), the role and,
 * for an event manager, which event. Making someone an admin, or removing the password of an
 * account an invite link set up, asks for their address to be typed again.
 */
export function GrantDialog({
  open,
  onOpenChange,
  initialEmail = '',
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  initialEmail?: string
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <GrantForm
          initialEmail={initialEmail}
          onDone={() => {
            onOpenChange(false)
          }}
        />
      )}
    </Dialog>
  )
}

function GrantForm({ initialEmail, onDone }: { initialEmail: string; onDone: () => void }) {
  const client = useQueryClient()
  const events = useEvents()
  const [email, setEmail] = useState(initialEmail)
  const [role, setRole] = useState<GrantableRole>('event-manager')
  const [eventId, setEventId] = useState(EVERY_EVENT)
  const [unproven, setUnproven] = useState<string | null>(null)
  const [reclaim, setReclaim] = useState(false)
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [emailError, setEmailError] = useState<string | null>(null)

  const address = email.trim().toLowerCase()
  const needsTyping = role === 'admin' || reclaim
  const typedOk = !needsTyping || typed.trim().toLowerCase() === address

  const submit = async (event: SyntheticEvent) => {
    event.preventDefault()
    if (!address) {
      setEmailError('Enter the email address they sign in with.')
      return
    }
    if (!typedOk) return
    setBusy(true)
    setProblem(null)
    setEmailError(null)
    try {
      const result = await grantRole(client, {
        email: address,
        role,
        event_id: role === 'event-manager' && eventId !== EVERY_EVENT ? eventId : null,
        reclaim,
      })
      const who = result.person.display_name || result.person.email
      toast.success(
        result.granted
          ? `${who} is now ${role === 'admin' ? 'a FaithTech admin' : 'an event manager'}`
          : `${who} already had that role. Nothing changed.`,
      )
      onDone()
    } catch (error) {
      if (error instanceof ApiError && error.code === 'account_unproven') {
        setUnproven(error.message)
      } else if (error instanceof ApiError && error.code === 'invalid_email') {
        setEmailError(error.message)
      } else {
        setProblem(messageFor(error))
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <DialogContent>
      <form className="grid gap-4" onSubmit={(event) => void submit(event)} noValidate>
        <DialogHeader>
          <DialogTitle>Give someone a role</DialogTitle>
          <DialogDescription>
            If they haven&apos;t signed in yet, their account is made now and becomes theirs the
            first time they sign in with this address.
          </DialogDescription>
        </DialogHeader>
        <FormField label="Email address" required error={emailError}>
          <Input
            type="email"
            autoComplete="off"
            value={email}
            onChange={(e) => {
              setEmail(e.target.value)
              setEmailError(null)
              setUnproven(null)
              setReclaim(false)
            }}
          />
        </FormField>
        <FormField label="Role">
          <Select
            value={role}
            onChange={(e) => {
              setRole(e.target.value === 'admin' ? 'admin' : 'event-manager')
            }}
          >
            <option value="event-manager">{ROLE_LABELS['event-manager']}</option>
            <option value="admin">{ROLE_LABELS.admin}</option>
          </Select>
        </FormField>
        {role === 'event-manager' ? (
          <FormField
            label="Event"
            description="An event manager of every event also manages events made later."
          >
            <Select
              value={eventId}
              onChange={(e) => {
                setEventId(e.target.value)
              }}
            >
              <option value={EVERY_EVENT}>Every event</option>
              {(events.data ?? []).map((ev) => (
                <option key={ev.id} value={ev.id}>
                  {ev.name}
                </option>
              ))}
            </Select>
          </FormField>
        ) : (
          <Alert variant="warning" icon>
            <p className="col-start-2">
              A FaithTech admin can do everything: every event, the AI gateway, keys and
              everyone&apos;s roles.
            </p>
          </Alert>
        )}
        {unproven && (
          <Alert variant="destructive" icon>
            <div className="col-start-2 grid gap-3">
              <p role="alert">{unproven}</p>
              <FormField
                layout="inline"
                label="Remove its password and sign it out everywhere, then give the role"
                description="Its sessions, Creator sign-ins and open invite links end too. Only someone who can read the email can sign in after this."
              >
                <Checkbox
                  checked={reclaim}
                  onCheckedChange={(v) => {
                    setReclaim(v === true)
                  }}
                />
              </FormField>
            </div>
          </Alert>
        )}
        {needsTyping && address && (
          <FormField
            label={
              <>
                Type <span className="font-mono font-semibold">{address}</span> to confirm
              </>
            }
          >
            <Input
              value={typed}
              autoComplete="off"
              spellCheck={false}
              onChange={(e) => {
                setTyped(e.target.value)
              }}
            />
          </FormField>
        )}
        {problem && (
          <p role="alert" className="text-sm font-medium text-destructive">
            {problem}
          </p>
        )}
        <DialogFooter>
          <DialogClose asChild>
            <Button type="button" variant="outline">
              Cancel
            </Button>
          </DialogClose>
          <Button
            type="submit"
            variant={reclaim ? 'destructive' : 'default'}
            busy={busy}
            disabled={(unproven !== null && !reclaim) || !typedOk}
          >
            {busy ? 'Giving the role…' : reclaim ? 'Remove password and give role' : 'Give role'}
          </Button>
        </DialogFooter>
      </form>
    </DialogContent>
  )
}
