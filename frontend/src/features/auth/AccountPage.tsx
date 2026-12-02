import { useMutation, useQueryClient } from '@tanstack/react-query'
import { KeyRoundIcon, MailIcon } from 'lucide-react'
import { useState, type ReactNode, type SubmitEvent } from 'react'
import { useLocation } from 'react-router'

import { roleLabel } from '../../app/auth/roles'
import { SESSION_QUERY_KEY, useCurrentUser, type SessionUser } from '../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Avatar } from '../../components/ui/avatar'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { PageHeader } from '../../components/ui/page-header'
import { SettingsSection } from '../../components/ui/settings-section'
import { toast } from '../../components/ui/toast'
import { ConnectedComputers } from '../device/ConnectedComputers'
import { useHome } from '../home/api'
import { DeleteAccount, DownloadData } from '../privacy/YourDataSection'
import { errorMessage, updateName } from './api'

const NAME_FORM_ID = 'account-name-form'
const NAME_INPUT_ID = 'account-display-name'

/**
 * Your account, as settings sections (T-15): profile, how you sign in, the computers signed in
 * to Creator, your data, and a danger zone last. Behind the route guard, so there is always a
 * user.
 */
export function AccountPage() {
  const user = useCurrentUser()
  const location = useLocation()
  const passwordRemoved =
    (location.state as { passwordRemoved?: boolean } | null)?.passwordRemoved === true
  if (!user) return null
  return (
    <div className="mx-auto w-full max-w-content">
      <PageHeader
        title="Your account"
        description="Your profile, how you sign in, and what PathCreators keeps about you."
      />
      {passwordRemoved && (
        <Alert variant="info" icon data-testid="password-removed" className="mb-section">
          <AlertTitle>This account is yours now.</AlertTitle>
          <AlertDescription>
            <p>
              This account was set up from an invite link. Signing in with your email proved the
              address is yours, so the password set through the invite link was removed and everyone
              else using the account was signed out.
            </p>
            <p>
              Sign in with an email link or code from now on. If you&apos;d like a password (or you
              set that one yourself), ask your organiser for a reset link. If you&apos;re on a team
              you don&apos;t know, you can leave it.
            </p>
          </AlertDescription>
        </Alert>
      )}

      <div>
        <ProfileSection user={user} />

        <SettingsSection title="Sign-in and security" description="How you get into PathCreators.">
          <SignInWay
            icon={<MailIcon />}
            title="Email code or link"
            status={
              <Badge variant="success" dot>
                On
              </Badge>
            }
          >
            Each time you sign in, we email{' '}
            <strong className="text-foreground">{user.email}</strong> a 6-digit code and a link. No
            password needed.
          </SignInWay>
          <SignInWay icon={<KeyRoundIcon />} title="Password">
            If you chose a password from an invite link, you can sign in with it too. To change it,
            or if you forgot it, ask your organiser for a reset link: it lets you choose a new one.
          </SignInWay>
        </SettingsSection>

        <SettingsSection
          title="Your devices"
          description="Computers signed in to Creator with your account. Signing one out stops its AI access straight away."
        >
          <ConnectedComputers />
        </SettingsSection>

        <SettingsSection
          title="Your data"
          description="A copy of everything we keep about you, whenever you want it."
        >
          <DownloadData />
        </SettingsSection>

        <SettingsSection
          title="Danger zone"
          description="Leave PathCreators for good."
          tone="danger"
        >
          <DeleteAccount email={user.email} />
        </SettingsSection>
      </div>
    </div>
  )
}

function SignInWay({
  icon,
  title,
  status,
  children,
}: {
  icon: ReactNode
  title: string
  status?: ReactNode
  children: ReactNode
}) {
  return (
    <div className="flex gap-3">
      <div
        aria-hidden="true"
        className="flex size-9 shrink-0 items-center justify-center rounded-md border bg-subtle text-muted-foreground [&_svg]:size-4"
      >
        {icon}
      </div>
      <div className="grid gap-1">
        <h3 className="flex flex-wrap items-center gap-2 type-label text-foreground">
          {title}
          {status}
        </h3>
        <p className="text-sm text-muted-foreground">{children}</p>
      </div>
    </div>
  )
}

/**
 * Your name, email and roles. Save (in the section's footer, outside the form: it submits the
 * form by id) works only once the name has changed; a toast confirms it.
 */
/**
 * Your role on your current team, as the sidebar shows it under your name (#20): a builder
 * isn't only a "Participant".
 */
function TeamRole({ user }: { user: SessionUser }) {
  const team = useHome(user).data?.team
  if (!team) return null
  const role = team.my_role === 'leader' ? 'leader' : team.is_builder ? 'builder' : 'member'
  return (
    <li>
      <Badge variant="outline">
        {roleLabel(role)} on {team.name}
      </Badge>
    </li>
  )
}

function ProfileSection({ user }: { user: SessionUser }) {
  const client = useQueryClient()
  const [saved, setSaved] = useState(user.display_name)
  const [name, setName] = useState(user.display_name)
  const [problem, setProblem] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: (value: string) => updateName(client, value),
    onSuccess: async (_user, value) => {
      setSaved(value)
      // Save turns off again (nothing left to save): keep focus in the form, not on the page.
      document.getElementById(NAME_INPUT_ID)?.focus()
      toast.success('Name saved', { description: `Your team sees you as ${value}.` })
      await client.invalidateQueries({ queryKey: SESSION_QUERY_KEY })
    },
    onError: (error) => {
      setProblem(errorMessage(error))
    },
  })
  const changed = name.trim() !== saved

  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!name.trim()) {
      setProblem('Add your name, so your team knows who you are.')
      document.getElementById(NAME_INPUT_ID)?.focus()
      return
    }
    if (!changed) return
    setProblem(null)
    save.mutate(name.trim())
  }

  return (
    <SettingsSection
      title="Profile"
      description="Your team and the organisers see your name."
      footer={
        <Button
          type="submit"
          form={NAME_FORM_ID}
          disabled={!changed && !save.isPending}
          busy={save.isPending}
        >
          {save.isPending ? 'Saving…' : 'Save name'}
        </Button>
      }
    >
      <div className="flex items-center gap-3">
        <Avatar name={user.display_name} size="lg" />
        <div className="grid min-w-0">
          <p data-testid="account-name" className="truncate font-medium text-foreground">
            {user.display_name}
          </p>
          <p className="truncate text-sm text-muted-foreground">{user.email}</p>
        </div>
      </div>
      <form id={NAME_FORM_ID} noValidate onSubmit={submit}>
        <FormField label="Your name" error={problem}>
          <Input
            id={NAME_INPUT_ID}
            name="display_name"
            autoComplete="name"
            maxLength={100}
            value={name}
            onChange={(event) => {
              setName(event.target.value)
              setProblem(null)
            }}
          />
        </FormField>
      </form>
      <div className="grid gap-2">
        <p className="type-label text-foreground">Roles</p>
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
          <TeamRole user={user} />
        </ul>
      </div>
    </SettingsSection>
  )
}
