import { useQueryClient } from '@tanstack/react-query'
import { useState, type SyntheticEvent } from 'react'

import { ExternalLinkIcon } from 'lucide-react'

import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { buttonVariants } from '../../components/ui/button-variants'
import { CopyField } from '../../components/ui/copy-button'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { Skeleton } from '../../components/ui/skeleton'
import { SectionLink } from '../team-page/layout/SectionLink'
import type { Team } from '../teams/api'
import { linkClass } from '../teams/format'
import {
  createRepository,
  repoErrorMessage,
  repositoryQueryKey,
  useTeamRepository,
  type TeamRepository,
} from './api'

/**
 * The team's GitHub repository on the team page (E07.S2): the leader's Create repository with a
 * name suggestion, the builders who still need a GitHub username, and every member's invitation
 * with "Resend".
 */
export function RepositorySection({
  team,
  hostingFrom,
}: {
  team: Team
  /** When the team's hosting space gets set up, if that's still to come (a formatted day). */
  hostingFrom?: string | null
}) {
  const repo = useTeamRepository(team.id)
  if (repo.isPending) {
    return (
      <div aria-busy="true" className="grid gap-3 rounded-lg border bg-card p-5">
        <span role="status" className="sr-only">
          Loading your repository…
        </span>
        <Skeleton className="h-5 w-48" />
        <Skeleton className="h-10 w-full" />
      </div>
    )
  }
  if (repo.isError) {
    return (
      <Alert
        variant="destructive"
        role="alert"
        icon
        title="We couldn't load your repository."
        action={
          <Button variant="outline" size="sm" onClick={() => void repo.refetch()}>
            Try again
          </Button>
        }
      >
        <p>{repoErrorMessage(repo.error)}</p>
      </Alert>
    )
  }
  const data = repo.data
  return (
    <div className="grid gap-4">
      <Stage team={team} data={data} hostingFrom={hostingFrom} />
      <MissingUsernames data={data} />
      {data.stage === 'ready' && <Invitations team={team} data={data} />}
    </div>
  )
}

function Stage({
  team,
  data,
  hostingFrom,
}: {
  team: Team
  data: TeamRepository
  hostingFrom?: string | null
}) {
  switch (data.stage) {
    case 'not_approved':
      return (
        <p className="text-muted-foreground">
          Your team gets a GitHub repository, a shared home for your code, once it's approved.
        </p>
      )
    case 'waiting_for_environment':
      // Hosting waits until a few days before AI access opens: say when, as the Hosting
      // section does (#8), rather than "now".
      if (hostingFrom) {
        return (
          <p>
            We set up your team's hosting space and database on {hostingFrom}. Your team leader can
            create the repository from then.
          </p>
        )
      }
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
  const url = repo?.url && /^https:\/\//.test(repo.url) ? repo.url : null
  return (
    <div className="grid gap-3">
      <div className="grid gap-3 rounded-lg border bg-card p-5">
        <p>
          Your team's repository is ready. Every change pushed to its main branch goes live on your
          team's web address.
        </p>
        {repo?.full_name && (
          <div className="grid gap-2">
            <CopyField
              value={repo.full_name}
              label="Repository"
              copyLabel="Copy the repository name"
              copiedMessage="Repository name copied"
            />
            {url && (
              <a
                className={buttonVariants({
                  variant: 'outline',
                  className: 'max-sm:h-11 w-full sm:w-fit',
                })}
                href={url}
                target="_blank"
                rel="noreferrer"
              >
                Open the repository on GitHub
                <ExternalLinkIcon aria-hidden="true" />
                <span className="sr-only"> (opens in a new tab)</span>
              </a>
            )}
          </div>
        )}
        {!repo?.full_name && url && (
          <p>
            <a className={linkClass} href={url} target="_blank" rel="noreferrer">
              Open the repository on GitHub
            </a>
          </p>
        )}
      </div>
      {data.orphaned_repository && (
        <Alert variant="warning" icon title="An earlier attempt left a repository behind.">
          <p className="col-start-2 text-muted-foreground">
            <span className="font-mono text-sm">{data.orphaned_repository}</span> was made by an
            earlier attempt under another name and isn't used by this team. Archive or delete it on
            GitHub.
          </p>
        </Alert>
      )}
      {data.deploy_secret_warning && (
        <Alert variant="warning" icon title="Any branch can read this team's deploy credential.">
          <p className="col-start-2 text-muted-foreground">{data.deploy_secret_warning}</p>
        </Alert>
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

/**
 * Who has joined the repository on GitHub, in one line (audit T-09: the people are listed once,
 * in the Team tab's members table, which has each person's GitHub status and "Resend").
 */
function Invitations({ data }: { team: Team; data: TeamRepository }) {
  const joined = data.members.filter((m) => m.status === 'accepted').length
  const waiting = data.members.length - joined
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-lg border bg-card px-5 py-4">
      <p data-testid="github-joined">
        <span className="font-medium tabular-nums">
          {joined} of {data.members.length}
        </span>{' '}
        {data.members.length === 1 ? 'person has' : 'people have'} joined on GitHub
        {waiting > 0 && (
          <span className="text-muted-foreground">
            {' '}
            · {waiting} still {waiting === 1 ? 'needs' : 'need'} to accept
          </span>
        )}
      </p>
      <SectionLink to="members" className="text-sm">
        See everyone’s GitHub invitation
      </SectionLink>
    </div>
  )
}
