import { useQueryClient } from '@tanstack/react-query'
import { ExternalLinkIcon, PresentationIcon } from 'lucide-react'
import { useState } from 'react'

import { ApiError } from '../../../app/auth/session'
import { cn } from '../../../components/cn'
import { Alert, AlertDescription, AlertTitle } from '../../../components/ui/alert'
import { Button } from '../../../components/ui/button'
import { buttonVariants } from '../../../components/ui/button-variants'
import { errorMessage, useTeam } from '../../teams/api'
import { ConfirmDialog } from '../../teams/ConfirmDialog'
import { Skeleton } from '../../../components/ui/skeleton'
import { useMediaQuery } from '../../../components/ui/use-media-query'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'
import { SectionSkeleton } from './_skeleton'
import { MIRO_ALLOW, MIRO_SANDBOX, miroUrl, replaceBoard, useTeamBoard } from './_miro-board-api'

/**
 * The team's Miro board, embedded, with an "Open in Miro" link (E08.S1, BRN-01, A-6). Only the
 * team's members (and its event managers) get the links from the API; everyone else gets 404.
 */
function MiroBoard({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  const board = useTeamBoard(teamId, team !== undefined)
  const client = useQueryClient()
  if (!team) return null

  if (board.isPending) return <SectionSkeleton label="Loading your team's board…" tall />
  if (board.isError) {
    if (board.error instanceof ApiError && board.error.status === 404) {
      return <p className="text-muted-foreground">Only the team's members can see its board.</p>
    }
    return (
      <Alert variant="destructive" role="alert">
        <AlertTitle>We couldn't load your team's Miro board.</AlertTitle>
        <AlertDescription>
          <p>{errorMessage(board.error)}</p>
          <div>
            <Button variant="outline" size="sm" onClick={() => void board.refetch()}>
              Try again
            </Button>
          </div>
        </AlertDescription>
      </Alert>
    )
  }

  const data = board.data
  const embed = miroUrl(data.embed_url)
  const link = miroUrl(data.view_link)
  if (data.status === 'ready' && embed && link) {
    return (
      <div className="grid gap-3">
        <p className="max-w-prose">
          {data.message}
          {data.mode === 'frame_per_team' &&
            " Your team's frame is on one board shared by every team at this event, so every team can see and edit every other team's frame. Please keep to yours."}
        </p>
        <BoardFrame title={`${team.name}'s Miro board`} src={embed} />
        <a
          href={link}
          target="_blank"
          rel="noopener noreferrer"
          className={buttonVariants({ variant: 'outline' })}
        >
          Open in Miro
          <ExternalLinkIcon aria-hidden="true" />
          <span className="sr-only"> (opens in a new tab)</span>
        </a>
        <p className="text-sm text-muted-foreground">
          Anyone with this board's link can edit it, so share it only with your team.
        </p>
        {data.can_replace && (
          <div className="space-y-2">
            <p className="text-sm">
              Someone left the team, or the link got out? Get a new link: your board and its work
              move to a new board, and the old link stops working.
            </p>
            <ConfirmDialog
              trigger="Get a new board link"
              title="Get a new board link?"
              description="We copy your board, with everything on it, to a new board. The old link stops working for everyone, so your team needs to use the new board on this page. Anyone still holding the old link loses access."
              confirmLabel="Get a new link"
              pendingLabel="Making the new board…"
              onConfirm={() => replaceBoard(client, teamId)}
            />
          </div>
        )}
      </div>
    )
  }

  if (data.status === 'preparing') {
    return (
      <div className="grid gap-3">
        <p role="status" aria-live="polite">
          {data.message}
        </p>
        <BoardPlaceholder />
      </div>
    )
  }
  if (data.status === 'failed' || data.status === 'not_set_up' || data.status === 'ready') {
    // `ready` lands here only if a link wasn't a Miro link: treat it as a failure.
    return (
      <Alert variant={data.status === 'not_set_up' ? 'info' : 'warning'} role="status">
        <AlertTitle>
          {data.status === 'not_set_up'
            ? "Your team's board isn't ready yet."
            : "We couldn't make your team's Miro board."}
        </AlertTitle>
        <AlertDescription>
          <p>
            {data.status === 'ready'
              ? 'Let your event manager know, so a FaithTech admin can look at it.'
              : data.message}
          </p>
          {data.problem && (
            <p>
              <span className="font-medium">What went wrong: </span>
              {data.problem}
            </p>
          )}
        </AlertDescription>
      </Alert>
    )
  }
  return <p className="text-muted-foreground">{data.message}</p>
}

/** A board-shaped placeholder, quiet, while the board is made or loads (audit T-10). */
function BoardPlaceholder({ className }: { className?: string }) {
  return (
    <div
      aria-hidden="true"
      className={cn(
        'relative grid h-[min(70vh,640px)] place-items-center overflow-hidden rounded-lg border bg-subtle',
        className,
      )}
    >
      <div className="absolute inset-0 grid grid-cols-6 gap-4 p-6 opacity-60">
        {Array.from({ length: 12 }, (_, i) => (
          <Skeleton key={i} className={i % 3 === 0 ? 'h-16' : 'h-10'} />
        ))}
      </div>
      <PresentationIcon className="relative size-8 text-muted-foreground" />
    </div>
  )
}

/**
 * The embedded board. A placeholder shows until Miro's page has loaded (no blank white box). On
 * phones the board loads only when asked: it is heavy, and Open in Miro works better there.
 */
function BoardFrame({ title, src }: { title: string; src: string }) {
  const wide = useMediaQuery('(min-width: 40rem)')
  const [asked, setAsked] = useState(false)
  const [loaded, setLoaded] = useState(false)
  if (!wide && !asked) {
    return (
      <div className="grid place-items-center gap-3 rounded-lg border border-dashed bg-subtle p-8 text-center">
        <PresentationIcon aria-hidden="true" className="size-8 text-muted-foreground" />
        <p className="max-w-xs text-sm text-muted-foreground">
          The board is easier to use in the Miro app on a phone. You can still load it here.
        </p>
        <Button
          variant="outline"
          className="h-11"
          onClick={() => {
            setAsked(true)
          }}
        >
          Load the board here
        </Button>
      </div>
    )
  }
  return (
    <div className="relative overflow-hidden rounded-lg border bg-card">
      {!loaded && <BoardPlaceholder className="absolute inset-0 rounded-none border-0" />}
      <iframe
        title={title}
        src={src}
        sandbox={MIRO_SANDBOX}
        allow={MIRO_ALLOW}
        allowFullScreen
        loading="lazy"
        referrerPolicy="strict-origin-when-cross-origin"
        onLoad={() => {
          setLoaded(true)
        }}
        className={cn('block h-[min(70vh,640px)] w-full', !loaded && 'opacity-0')}
      />
    </div>
  )
}

export const section: TeamPageSection = {
  id: 'miro-board',
  title: 'Brainstorming board',
  linkLabel: 'Go to your team board',
  order: 10,
  tab: 'ideas',
  Component: MiroBoard,
  visible: (team) => team.status !== 'withdrawn',
}
