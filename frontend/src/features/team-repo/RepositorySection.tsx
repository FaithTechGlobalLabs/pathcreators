import { useQueryClient } from '@tanstack/react-query'
import { useState, type SyntheticEvent } from 'react'

import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import type { Team } from '../teams/api'
import {
  createRepository,
  repoErrorMessage,
  repositoryQueryKey,
  resendInvite,
  useTeamRepository,
  type InviteStatus,
  type MemberInvite,
  type TeamRepository,
} from './api'

type BadgeVariant = 'outline' | 'info' | 'success' | 'warning' | 'destructive'

/** What each invitation status looks like (GIT-05: not invited / pending / accepted). */
const STATUS: Record<InviteStatus, { label: string; variant: BadgeVariant; help: string }> = {
  no_username: {
    label: 'No GitHub username yet',
    variant: 'outline',
    help: 'Invited automatically once they add their GitHub username in their intake.',
  },
  username_unconfirmed: {
    label: 'Username not confirmed',
    variant: 'outline',
    help: 'Invited automatically once they confirm their GitHub username in their intake.',
  },
  not_invited: {
    label: 'Not invited yet',
    variant: 'outline',
    help: 'Their invitation goes out within a minute.',
  },
  pending: {
    label: 'Invitation sent',
    variant: 'info',
    help: 'GitHub emailed them an invitation. They need to open it and accept it.',
  },
  accepted: { label: 'Joined', variant: 'success', help: '' },
  expired: {
    label: 'Invitation expired',
    variant: 'warning',
    help: 'GitHub invitations last 7 days. Send a new one.',
  },
  failed: { label: "Couldn't invite", variant: 'destructive', help: '' },
  removed_on_github: { label: 'Removed on GitHub', variant: 'destructive', help: '' },
  removing: { label: 'Leaving', variant: 'outline', help: 'Their access is being removed.' },
  account_gone: {
    label: 'GitHub account gone',
    variant: 'destructive',
    help: 'That GitHub account no longer exists. They need to add their current GitHub username in their intake.',
  },
}

/**
 * The team's GitHub repository on the team page (E07.S2): the leader's Create repository with a
 * name suggestion, the builders who still need a GitHub username, and every member's invitation
 * with "Resend".
 */
export function RepositorySection({ team }: { team: Team }) {
  const repo = useTeamRepository(team.id)
  if (repo.isPending) {
    return (
      <p role="status" className="text-muted-foreground">
        Loading your repository…
      </p>
    )
  }
  if (repo.isError) {
    return (
      <Alert variant="destructive" role="alert">
        <AlertTitle>We couldn't load your repository.</AlertTitle>
        <AlertDescription>
          <p>{repoErrorMessage(repo.error)}</p>
          <div>
            <Button variant="outline" size="sm" onClick={() => void repo.refetch()}>
              Try again
            </Button>
          </div>
        </AlertDescription>
      </Alert>
    )
  }
  const data = repo.data
  return (
    <div className="space-y-4">
      <Stage team={team} data={data} />
      <MissingUsernames data={data} />
      {data.stage === 'ready' && <Invitations team={team} data={data} />}
    </div>
  )
}

function Stage({ team, data }: { team: Team; data: TeamRepository }) {
  switch (data.stage) {
    case 'not_approved':
      return (
        <p className="text-muted-foreground">
          Your team gets a GitHub repository, a shared home for your code, once it's approved.
        </p>
      )
    case 'waiting_for_environment':
      return (
        <p role="status">
          We're setting up your team's hosting space and database. Your team leader can create the
          repository as soon as that's done.
        </p>
      )
    case 'can_create':
      return data.can_create ? (
        <CreateForm team={team} data={data} />
      ) : (
        <p>
          Your team is ready for its repository, a shared home for your code on GitHub. Your team
          leader creates it from this page.
        </p>
      )
    case 'creating':
      return (
        <p role="status">
          Creating your repository and inviting your team on GitHub. This takes about a minute.
        </p>
      )
    case 'failed':
      return (
        <div className="space-y-3">
          <Alert variant="destructive" role="alert">
            <AlertTitle>We couldn't finish creating your repository.</AlertTitle>
            <AlertDescription>
              {data.error && <p>{data.error}</p>}
              <p>
                {data.can_create
                  ? 'You can try again. If it keeps failing, use Get help.'
                  : 'Your team leader can try again from this page.'}
              </p>
            </AlertDescription>
          </Alert>
          {data.can_create && <CreateForm team={team} data={data} retry />}
        </div>
      )
    case 'ready':
      return <Ready data={data} />
  }
}

function CreateForm({
  team,
  data,
  retry = false,
}: {
  team: Team
  data: TeamRepository
  retry?: boolean
}) {
  const client = useQueryClient()
  const [name, setName] = useState(data.suggested_name ?? '')
  const [error, setError] = useState<string | undefined>()
  const [pending, setPending] = useState(false)

  const submit = async (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (!name.trim()) {
      setError('Give the repository a name, like the one suggested.')
      return
    }
    setError(undefined)
    setPending(true)
    try {
      client.setQueryData(
        repositoryQueryKey(team.id),
        await createRepository(client, team.id, name),
      )
    } catch (problem) {
      setError(repoErrorMessage(problem))
      setPending(false)
    }
  }

  return (
    <form className="grid max-w-xl gap-3" noValidate onSubmit={(e) => void submit(e)}>
      {!retry && (
        <p>
          Your team is ready for its repository: one shared home for your code on GitHub. When you
          create it, everyone on the team with a GitHub username gets an invitation, and every
          change pushed to it goes live on your team's web address.
        </p>
      )}
      <FormField
        label="Repository name"
        description="Lower-case letters, numbers and hyphens. Only your team and FaithTech can see it."
        error={error}
      >
        <Input
          value={name}
          autoComplete="off"
          spellCheck={false}
          onChange={(e) => {
            setName(e.target.value)
          }}
        />
      </FormField>
      <div>
        <Button type="submit" disabled={pending}>
          {pending ? 'Creating…' : retry ? 'Try again' : 'Create repository'}
        </Button>
      </div>
    </form>
  )
}

function Ready({ data }: { data: TeamRepository }) {
  const repo = data.repository
  return (
    <div className="space-y-2">
      <p>
        Your team's repository is ready
        {repo?.full_name ? (
          <>
            : <span className="font-mono text-sm">{repo.full_name}</span>
          </>
        ) : (
          '.'
        )}{' '}
        Every change pushed to its main branch goes live on your team's web address.
      </p>
      {data.orphaned_repository && (
        <Alert variant="warning">
          <AlertTitle>An earlier attempt left a repository behind.</AlertTitle>
          <AlertDescription>
            <p>
              <span className="font-mono text-sm">{data.orphaned_repository}</span> was made by an
              earlier attempt under another name and isn't used by this team. Archive or delete it
              on GitHub.
            </p>
          </AlertDescription>
        </Alert>
      )}
      {data.deploy_secret_warning && (
        <Alert variant="warning">
          <AlertTitle>Any branch can read this team&apos;s deploy credential.</AlertTitle>
          <AlertDescription>
            <p>{data.deploy_secret_warning}</p>
          </AlertDescription>
        </Alert>
      )}
      {repo?.url && (
        <p>
          <a
            className="font-medium text-primary underline underline-offset-4"
            href={repo.url}
            target="_blank"
            rel="noreferrer"
          >
            Open the repository on GitHub
          </a>
        </p>
      )}
    </div>
  )
}

function MissingUsernames({ data }: { data: TeamRepository }) {
  const missing = data.missing_usernames
  if (missing.length === 0 || data.stage === 'not_approved') return null
  const names = missing.map((m) => m.display_name)
  const list =
    names.length === 1
      ? names[0]
      : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
  return (
    <Alert variant="warning">
      <AlertTitle>
        {names.length === 1 ? `${list} needs` : `${list} need`} to add a GitHub username before they
        can be invited.
      </AlertTitle>
      <AlertDescription>
        <p>
          {data.stage === 'can_create' ? 'You can create the repository now. ' : ''}
          They add it in the intake on this page, and get their invitation automatically within a
          minute.
        </p>
        <ul className="list-disc pl-5">
          {missing.map((m) => (
            <li key={m.user_id}>
              {m.display_name}:{' '}
              {m.reason === 'missing' ? 'no username yet' : 'username not confirmed yet'}
            </li>
          ))}
        </ul>
      </AlertDescription>
    </Alert>
  )
}

function Invitations({ team, data }: { team: Team; data: TeamRepository }) {
  const [problem, setProblem] = useState<string | null>(null)
  return (
    <div className="space-y-3">
      <h3 className="font-semibold">Invitations</h3>
      {problem && (
        <p role="alert" className="text-sm font-medium text-destructive">
          {problem}
        </p>
      )}
      <ul className="grid gap-3" aria-label="GitHub invitations">
        {data.members.map((member) => (
          <InviteRow
            key={member.user_id}
            team={team}
            member={member}
            resendsPerDay={data.resends_per_day}
            onProblem={setProblem}
          />
        ))}
      </ul>
    </div>
  )
}

function InviteRow({
  team,
  member,
  resendsPerDay,
  onProblem,
}: {
  team: Team
  member: MemberInvite
  resendsPerDay: number
  onProblem: (message: string | null) => void
}) {
  const client = useQueryClient()
  const [pending, setPending] = useState(false)
  const [sent, setSent] = useState(false)
  const status = STATUS[member.status]
  const isMe = member.user_id === team.my_user_id

  const resend = async () => {
    setPending(true)
    setSent(false)
    onProblem(null)
    try {
      client.setQueryData(
        repositoryQueryKey(team.id),
        await resendInvite(client, team.id, member.user_id),
      )
      setSent(true)
    } catch (error) {
      onProblem(repoErrorMessage(error))
    } finally {
      setPending(false)
    }
  }

  const help =
    member.status === 'accepted'
      ? member.accepted_login
        ? `Joined as @${member.accepted_login} on GitHub.`
        : ''
      : member.status === 'pending' && isMe
        ? 'Check your email for an invitation from GitHub and accept it. You can also find it at github.com/notifications.'
        : (member.error ?? status.help)

  return (
    <li className="grid gap-2 rounded-lg border bg-card p-4 sm:grid-cols-[1fr_auto] sm:items-center">
      <div className="grid gap-1">
        <p className="font-medium">
          {member.display_name}
          {isMe && <span className="font-normal text-muted-foreground"> (you)</span>}
          {member.github_login && (
            <span className="font-normal text-muted-foreground"> · @{member.github_login}</span>
          )}
        </p>
        <Badge variant={status.variant}>{status.label}</Badge>
        {help && <p className="text-sm text-muted-foreground">{help}</p>}
        {sent && (
          <p role="status" className="text-sm">
            A new invitation is on its way.
          </p>
        )}
      </div>
      {member.can_resend && (
        <div>
          <Button
            variant="outline"
            size="sm"
            disabled={pending}
            aria-label={`Resend invitation to ${member.display_name}`}
            title={`At most ${String(resendsPerDay)} a day`}
            onClick={() => void resend()}
          >
            {pending ? 'Sending…' : 'Resend invite'}
          </Button>
        </div>
      )}
    </li>
  )
}
