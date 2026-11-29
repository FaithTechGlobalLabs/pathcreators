import { useQueryClient } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'

import { Badge } from '../../../components/ui/badge'
import { Button } from '../../../components/ui/button'
import {
  repoErrorMessage,
  repositoryQueryKey,
  resendInvite,
  useTeamRepository,
  type MemberInvite,
  type TeamRepository,
} from '../../team-repo/api'
import { useTeam, type Team } from '../../teams/api'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'

function isBuilder(team: Team): boolean {
  return team.members.some((m) => m.user_id === team.my_user_id && m.is_builder)
}

const link = 'font-medium text-primary underline underline-offset-4'

/**
 * A builder's own two steps to the team's code (E07.S3, INS-06): accept the GitHub invitation,
 * then let Creator download the repository. Reads the Repository section's data (same query),
 * so it costs no extra request.
 */
function BuilderRepo({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  const repo = useTeamRepository(teamId, Boolean(team))
  if (!team) return null
  if (repo.isPending) {
    return (
      <p role="status" className="text-muted-foreground">
        Loading your steps…
      </p>
    )
  }
  if (repo.isError) {
    return <p role="alert">{repoErrorMessage(repo.error)}</p>
  }
  const me = repo.data.members.find((m) => m.user_id === team.my_user_id)
  const accepted = me?.status === 'accepted'
  return (
    <ol className="max-w-2xl space-y-4" aria-label="Your steps to your team's code">
      <Step number={1} title="Accept your GitHub invitation" done={accepted}>
        <InviteStep team={team} data={repo.data} me={me} />
      </Step>
      <Step number={2} title="Get the code onto your computer" done={false}>
        <CloneStep data={repo.data} accepted={accepted} />
      </Step>
    </ol>
  )
}

function Step({
  number,
  title,
  done,
  children,
}: {
  number: number
  title: string
  done: boolean
  children: ReactNode
}) {
  return (
    <li className="grid gap-2 rounded-lg border bg-card p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-semibold">
          <span className="text-muted-foreground">{number}.</span> {title}
        </h3>
        {done && <Badge variant="success">Done</Badge>}
      </div>
      {children}
    </li>
  )
}

function InviteStep({
  team,
  data,
  me,
}: {
  team: Team
  data: TeamRepository
  me: MemberInvite | undefined
}) {
  const client = useQueryClient()
  const [pending, setPending] = useState(false)
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null)

  if (data.stage !== 'ready' || !data.repository?.url) {
    return (
      <p className="text-muted-foreground">
        Your team leader creates the team's repository first. GitHub emails you an invitation as
        soon as it exists.
      </p>
    )
  }
  if (!me) return null
  const login = me.github_login ? `@${me.github_login}` : 'your GitHub account'
  const invitationUrl = `${data.repository.url.replace(/\/$/, '')}/invitations`

  const resend = async () => {
    setPending(true)
    setMessage(null)
    try {
      client.setQueryData(
        repositoryQueryKey(team.id),
        await resendInvite(client, team.id, me.user_id),
      )
      setMessage({
        ok: true,
        text: 'A new invitation is on its way. Check your email from GitHub.',
      })
    } catch (error) {
      setMessage({ ok: false, text: repoErrorMessage(error) })
    } finally {
      setPending(false)
    }
  }

  let body: ReactNode
  switch (me.status) {
    case 'accepted':
      body = <p>You joined as @{me.accepted_login ?? me.github_login} on GitHub.</p>
      break
    case 'no_username':
    case 'username_unconfirmed':
    case 'account_gone':
      body = (
        <p>
          Add your GitHub username in your intake on this page (it must be your GitHub login).
          GitHub sends your invitation within a minute.
        </p>
      )
      break
    case 'pending':
      body = (
        <p>
          GitHub emailed you an invitation.{' '}
          <a className={link} href={invitationUrl} target="_blank" rel="noreferrer">
            Open your invitation on GitHub
          </a>{' '}
          while signed in as {login}, and click Accept invitation.
        </p>
      )
      break
    case 'expired':
      body = <p>Your invitation expired (they last 7 days). Send yourself a new one.</p>
      break
    case 'not_invited':
      body = <p>Your invitation goes out within a minute.</p>
      break
    case 'removing':
      body = <p>You're leaving this team, so your access is being removed.</p>
      break
    default:
      body = <p>Your invitation was declined or withdrawn. Send yourself a new one.</p>
  }
  return (
    <div className="grid gap-2">
      {body}
      {message && (
        <p
          role={message.ok ? 'status' : 'alert'}
          className={message.ok ? 'text-sm' : 'text-sm font-medium text-destructive'}
        >
          {message.text}
        </p>
      )}
      {me.can_resend && (
        <div>
          <Button variant="outline" size="sm" disabled={pending} onClick={() => void resend()}>
            {pending ? 'Sending…' : 'Send me a new invitation'}
          </Button>
        </div>
      )}
    </div>
  )
}

function CloneStep({ data, accepted }: { data: TeamRepository; accepted: boolean }) {
  const name = data.repository?.name ?? 'your-repository'
  if (!accepted) {
    return (
      <p className="text-muted-foreground">
        Once you've accepted, run <code className="font-mono">creator setup</code> again in your
        terminal. It downloads your team's code for you.
      </p>
    )
  }
  return (
    <div className="grid gap-2">
      <p>In your terminal, run:</p>
      <pre className="overflow-x-auto rounded-md border bg-muted p-3 font-mono text-sm">
        <code>creator setup</code>
      </pre>
      <p className="text-sm text-muted-foreground">
        It signs git in to GitHub as you (your browser opens if it needs to) and downloads the
        repository into <span className="font-mono">PathCreators/{name}</span> in your home folder.
        Prefer another folder? Run <code className="font-mono">creator repo folder</code> followed
        by the folder first. <code className="font-mono">creator doctor</code> checks it all.
        PathCreators never sees your GitHub password.
      </p>
    </div>
  )
}

export const section: TeamPageSection = {
  id: 'builder-repo',
  title: "Your team's code on your computer",
  linkLabel: 'Go to your team’s code',
  order: 20,
  group: 'build',
  Component: BuilderRepo,
  visible: (team) => team.status === 'approved' && isBuilder(team),
}
