import { ChevronDownIcon } from 'lucide-react'
import { useId, useState } from 'react'

import { cn } from '../../../components/cn'
import { Button } from '../../../components/ui/button'
import { QuickStart as QuickStartContent } from '../../quick-start/QuickStart'
import { useReadiness } from '../../readiness/api'
import { useTeam } from '../../teams/api'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'
import { useInspirationStatus } from './_inspiration-api'

const HIDDEN_KEY = (teamId: string) => `pathcreators-quick-start-hidden:${teamId}`

function readHidden(teamId: string): boolean {
  try {
    return localStorage.getItem(HIDDEN_KEY(teamId)) === '1'
  } catch {
    return false
  }
}

function writeHidden(teamId: string, hidden: boolean) {
  try {
    if (hidden) localStorage.setItem(HIDDEN_KEY(teamId), '1')
    else localStorage.removeItem(HIDDEN_KEY(teamId))
  } catch {
    // Private mode: it just won't be remembered.
  }
}

/**
 * What each tool is for, for someone who has never built (E11.S1, TBX-03). The words are in
 * features/quick-start/content.ts. It folds to one line once the checklist is done (or the event
 * has ended), or when the person hides it (remembered in this browser), so it doesn't stay
 * forever (audit T-08). Says
 * what to do with design inspiration only when it is switched on (T-07).
 */
function QuickStart({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  const onTeam = team !== undefined && team.my_role !== 'viewer' && team.status !== 'withdrawn'
  const readiness = useReadiness(teamId, onTeam)
  const inspiration = useInspirationStatus(
    teamId,
    team !== undefined && team.status !== 'withdrawn',
  )
  // Done with the checklist, or the event is over: the guide has done its job.
  const done =
    readiness.data !== undefined &&
    (readiness.data.done === readiness.data.total || readiness.data.environment === 'closed')
  const [hidden, setHidden] = useState(() => readHidden(teamId))
  const [shownAnyway, setShownAnyway] = useState(false)
  const bodyId = useId()
  if (!team) return null

  const me = team.members.find((m) => m.user_id === team.my_user_id)
  const folded = (hidden || done) && !shownAnyway
  const unavailable =
    inspiration.data &&
    inspiration.data.state !== 'ready' &&
    inspiration.data.state !== 'quota_reached'
      ? ['inspiration']
      : inspiration.isError
        ? ['inspiration']
        : []

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-muted-foreground">
          {folded
            ? 'What each tool is for, if you need a reminder.'
            : 'Read once; hide it when you know your way around.'}
        </p>
        <Button
          variant="ghost"
          size="sm"
          aria-expanded={!folded}
          aria-controls={bodyId}
          onClick={() => {
            if (folded) {
              setShownAnyway(true)
              setHidden(false)
              writeHidden(teamId, false)
            } else {
              setShownAnyway(false)
              setHidden(true)
              writeHidden(teamId, true)
            }
          }}
        >
          <ChevronDownIcon
            aria-hidden="true"
            className={cn('transition-transform', !folded && 'rotate-180')}
          />
          {folded ? 'Show the guide' : 'Hide the guide'}
        </Button>
      </div>
      <div id={bodyId} hidden={folded}>
        <QuickStartContent
          isBuilder={me?.is_builder ?? false}
          isLeader={team.my_role === 'leader'}
          unavailable={unavailable}
        />
      </div>
    </div>
  )
}

export const section: TeamPageSection = {
  id: 'quick-start',
  title: 'Getting started',
  linkLabel: 'Go to Getting started',
  order: 20,
  tab: 'overview',
  Component: QuickStart,
  // A withdrawn team has nothing to get started with (#5).
  visible: (team) => team.status !== 'withdrawn',
}
