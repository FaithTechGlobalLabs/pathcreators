import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, type SubmitEvent } from 'react'
import { useLocation } from 'react-router'

import { roleLabel } from '../../app/auth/roles'
import { SESSION_QUERY_KEY, useCurrentUser } from '../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { YourDataSection } from '../privacy/YourDataSection'
import { errorMessage, updateName } from './api'

/** Your name, email and roles. Behind the route guard, so there is always a user. */
export function AccountPage() {
  const user = useCurrentUser()
  const location = useLocation()
  const passwordRemoved =
    (location.state as { passwordRemoved?: boolean } | null)?.passwordRemoved === true
  if (!user) return null
  return (
    <section className="max-w-xl space-y-8">
      <h1 className="text-2xl">Your account</h1>
      {passwordRemoved && (
        <Alert variant="info" data-testid="password-removed">
          <AlertTitle>This account is yours now.</AlertTitle>
          <AlertDescription>
            <p>
              This account was set up from an invite link. Signing in with your email proved the
              address is yours, so the password set through the invite link was removed and everyone
              else using the account was signed out.
            </p>
            <p>
              Sign in with an email link or code from now on. If you'd like a password (or you set
              that one yourself), ask your organiser for a reset link. If you're on a team you don't
              know, you can leave it.
            </p>
          </AlertDescription>
        </Alert>
      )}
      <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-3">
        <dt className="text-muted-foreground">Name</dt>
        <dd data-testid="account-name">{user.display_name}</dd>
        <dt className="text-muted-foreground">Email</dt>
        <dd>{user.email}</dd>
        <dt className="text-muted-foreground">Roles</dt>
        <dd>
          <ul className="flex flex-wrap gap-2" aria-label="Your roles">
            {user.roles.map((role) => (
              <li key={role}>
                <Badge variant="secondary">{roleLabel(role)}</Badge>
              </li>
            ))}
            {user.event_roles.map(({ event_id, role }) => (
              <li key={`${role}-${event_id}`}>
                <Badge variant="outline">{roleLabel(role)} for one event</Badge>
              </li>
            ))}
          </ul>
        </dd>
      </dl>
      <NameForm current={user.display_name} />
      <YourDataSection email={user.email} />
    </section>
  )
}

function NameForm({ current }: { current: string }) {
  const client = useQueryClient()
  const [name, setName] = useState(current)
  const [problem, setProblem] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: (value: string) => updateName(client, value),
    onSuccess: () => client.invalidateQueries({ queryKey: SESSION_QUERY_KEY }),
    onError: (error) => {
      setProblem(errorMessage(error))
    },
  })

  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!name.trim()) {
      setProblem('Add your name, so your team knows who you are.')
      return
    }
    setProblem(null)
    save.mutate(name)
  }

  return (
    <form noValidate onSubmit={submit} className="space-y-4">
      <h2 className="text-lg font-semibold">Change your name</h2>
      <FormField
        label="Your name"
        description="Your team and event managers see this name."
        error={problem}
      >
        <Input
          name="display_name"
          autoComplete="name"
          maxLength={100}
          value={name}
          onChange={(event) => {
            setName(event.target.value)
            save.reset()
          }}
        />
      </FormField>
      <div className="flex items-center gap-3">
        <Button type="submit" disabled={save.isPending}>
          {save.isPending ? 'Saving…' : 'Save name'}
        </Button>
        <p role="status" className="text-sm text-muted-foreground">
          {save.isSuccess ? 'Saved.' : ''}
        </p>
      </div>
    </form>
  )
}
