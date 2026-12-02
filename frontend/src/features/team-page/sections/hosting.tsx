import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import { ApiError } from '../../../app/auth/session'
import { Button } from '../../../components/ui/button'
import { CodeBlock } from '../../../components/ui/code-block'
import { useTeam } from '../../teams/api'
import { eventHasEnded } from '../layout/phase'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'
import { SectionSkeleton } from './_skeleton'
import {
  cancelTransfer,
  databaseLink,
  day,
  moment,
  repoHref,
  requestTransfer,
  safeDownloadUrl,
  size,
  useTeamClose,
  type TeamClose,
} from './_hosting-api'

function problemText(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Something went wrong. Try again in a minute.'
}

function Repository({ close, teamId }: { close: TeamClose; teamId: string }) {
  const client = useQueryClient()
  const [sending, setSending] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const repo = close.repository
  const link = repoHref(repo.state === 'transferred' ? repo.transferred_url : repo.url)

  async function act(action: (c: typeof client, id: string) => Promise<unknown>) {
    setSending(true)
    setProblem(null)
    try {
      await action(client, teamId)
    } catch (error) {
      setProblem(problemText(error))
    } finally {
      setSending(false)
    }
  }

  let text: string
  switch (repo.state) {
    case 'none':
      text = "Your team didn't create a repository, so there's nothing to keep here."
      break
    case 'archiving':
    case 'archived':
      text = `Your repository is read-only now and stays in FaithTech's GitHub. Your team leader can move it to their own GitHub account until ${day(repo.offer_until)}.`
      break
    case 'transfer_requested':
      text = repo.transfer_notice_until
        ? `Your leader asked to move it to their GitHub account (${repo.transfer_to_login ?? 'their account'}). It moves on ${moment(repo.transfer_notice_until)} unless someone on the team cancels.`
        : `We're moving it to ${repo.transfer_to_login ?? 'your leader'}'s GitHub account. GitHub may email them to accept the move.`
      break
    case 'transferred':
      text = `It's in ${repo.transfer_to_login ?? 'your leader'}'s GitHub account now, and you can keep working on it there.`
      break
    case 'kept':
      text = "The offer to move it has ended. It stays in FaithTech's GitHub, read-only."
      break
    case 'failed':
      text = 'Something went wrong with your repository. The organisers can see it and will fix it.'
      break
    default:
      text = 'Your repository stays as it is until the event closes.'
  }
  return (
    <div className="space-y-2">
      <h3 className="font-semibold">Your code</h3>
      <p>{text}</p>
      {link && (
        <p>
          <a href={link} className="underline" target="_blank" rel="noreferrer">
            Open the repository on GitHub
            <span className="sr-only"> (opens in a new tab)</span>
          </a>
        </p>
      )}
      {repo.last_transfer_problem && <p className="text-sm">{repo.last_transfer_problem}</p>}
      {repo.can_request_transfer && (
        <>
          <Button onClick={() => void act(requestTransfer)} disabled={sending}>
            {sending ? 'Asking…' : 'Move it to my GitHub account'}
          </Button>
          <p className="text-sm text-muted-foreground">
            Everyone on your team gets an email and can cancel for a day before it moves.
          </p>
        </>
      )}
      {repo.can_cancel_transfer && (
        <Button variant="outline" onClick={() => void act(cancelTransfer)} disabled={sending}>
          {sending ? 'Cancelling…' : 'Cancel the move'}
        </Button>
      )}
      {!repo.can_request_transfer && repo.transfer_blocker && repo.state === 'archived' && (
        <p className="text-sm text-muted-foreground">{repo.transfer_blocker}</p>
      )}
      {problem && (
        <p role="alert" className="text-sm">
          {problem}
        </p>
      )}
    </div>
  )
}

function App({ close }: { close: TeamClose }) {
  const app = close.app
  let text: string
  switch (app.state) {
    case 'live':
      text = `Your live app stays online until ${day(app.remove_at)}, for demos and judging. Then we remove it.`
      break
    case 'removed':
      text = `Your app was removed on ${day(app.removed_at)}.`
      break
    case 'failed':
      text = 'Something went wrong removing your app. The organisers can see it.'
      break
    default:
      text = "Your team's app wasn't set up, so there's nothing to remove."
  }
  return (
    <div className="space-y-2">
      <h3 className="font-semibold">Your live app</h3>
      <p>{text}</p>
    </div>
  )
}

function Database({ close, teamId }: { close: TeamClose; teamId: string }) {
  const client = useQueryClient()
  const [sending, setSending] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const db = close.database

  async function download() {
    setSending(true)
    setProblem(null)
    try {
      const link = await databaseLink(client, teamId)
      const url = safeDownloadUrl(link.url)
      if (!url) throw new Error('unexpected link')
      window.location.assign(url)
    } catch (error) {
      setProblem(problemText(error))
    } finally {
      setSending(false)
    }
  }

  let text: string
  switch (db.state) {
    case 'copying':
      text = "We're making a copy of your app's database. It shows here in a minute."
      break
    case 'ready':
      text = `A copy of your app's database is ready${db.bytes != null ? ` (${size(db.bytes)})` : ''}. We delete the database and this copy on ${day(db.delete_at)}, so download it before then.`
      break
    case 'deleted':
      text = `Your app's database and its copy were deleted on ${day(db.deleted_at)}.`
      break
    case 'failed':
      text = 'Something went wrong copying your database. We keep it until the copy works.'
      break
    default:
      text = "Your team's app had no database, so there's nothing to download."
  }
  return (
    <div className="space-y-2">
      <h3 className="font-semibold">Your app's data</h3>
      <p>{text}</p>
      {db.can_download && (
        <>
          <Button variant="outline" onClick={() => void download()} disabled={sending}>
            {sending ? 'Getting the download…' : 'Download the database'}
          </Button>
          <p className="text-sm text-muted-foreground">
            It's a Postgres backup file. Each link works once. Load it into any Postgres database
            with:
          </p>
          <CodeBlock
            code="pg_restore --no-owner -d your-database-url file.dump"
            label="Load the backup into a database"
            title="Terminal"
            copyLabel="Copy the command"
            copiedMessage="Command copied"
            prompt
          />
        </>
      )}
      {problem && (
        <p role="alert" className="text-sm">
          {problem}
        </p>
      )}
    </div>
  )
}

function BeforeTheClose({ close, ended }: { close: TeamClose; ended: boolean }) {
  if (ended) {
    // The event is over but the close hasn't run yet: say so in the past tense (#28).
    return (
      <p className="text-muted-foreground">
        The event has ended. We're closing your team's hosting now; this shows what happens to your
        repository, your live app and its data, and how to keep them, as soon as that's done.
      </p>
    )
  }
  if (close.scheduled_for) {
    return (
      <p>
        We set up your team's hosting space and database on {moment(close.scheduled_for)}, a few
        days before AI access opens, so nothing costs money before then. You can create your
        repository from then.
      </p>
    )
  }
  const settingUp =
    close.environment_state === 'approved' || close.environment_state === 'provisioning'
  return (
    <p className="text-muted-foreground">
      {settingUp
        ? "We're setting up your team's hosting space and database now."
        : 'When the event closes, this shows what happens to your repository, your live app and its data, and how to keep them.'}
    </p>
  )
}

/**
 * "Hosting and after the event": when the team's hosting is set up (it waits for the lead
 * time before AI access opens), then what becomes of the repository, live app and database
 * once the event has closed (E13.S2, D-10), with the leader's repository transfer (and anyone's
 * cancel during its notice) and the members' database download.
 */
function Hosting({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  const close = useTeamClose(teamId, team !== undefined)
  if (!team || close.isError) return null
  if (close.isPending) return <SectionSkeleton label="Loading what happens after the event…" />
  const data = close.data
  if (!data.closed) return <BeforeTheClose close={data} ended={eventHasEnded(team)} />
  return (
    <div className="grid gap-4 [&>div]:rounded-lg [&>div]:border [&>div]:bg-card [&>div]:p-5">
      <Repository close={data} teamId={teamId} />
      <App close={data} />
      <Database close={data} teamId={teamId} />
    </div>
  )
}

export const section: TeamPageSection = {
  id: 'hosting',
  title: 'Hosting and after the event',
  linkLabel: 'Go to your hosting and what happens after the event',
  order: 90,
  tab: 'build',
  Component: Hosting,
  visible: (team) => team.status === 'approved' && team.my_role !== 'viewer',
}
