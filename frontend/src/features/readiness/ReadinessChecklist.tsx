import {
  CheckIcon,
  ChevronDownIcon,
  CircleAlertIcon,
  CircleIcon,
  HourglassIcon,
  type LucideIcon,
} from 'lucide-react'
import { useId, useState } from 'react'

import { ApiError } from '../../app/auth/session'
import { cn } from '../../components/cn'
import { Alert } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { Progress } from '../../components/ui/progress'
import { Skeleton } from '../../components/ui/skeleton'
import { StatusDot, type Status } from '../../components/ui/status-dot'
import { SectionLink } from '../team-page/layout/SectionLink'
import { errorMessage } from '../teams/api'
import { useReadiness, type ItemStatus, type Readiness, type ReadinessItem } from './api'
import { CHECKLIST_COPY, ENVIRONMENT_LABELS, ITEMS, sentenceFor, STATUS_LABELS } from './copy'

const STATUS_LOOK: Record<
  ItemStatus,
  { variant: 'success' | 'info' | 'outline' | 'destructive'; Icon: LucideIcon; ring: string }
> = {
  done: { variant: 'success', Icon: CheckIcon, ring: 'bg-success text-success-foreground' },
  todo: { variant: 'info', Icon: CircleIcon, ring: 'border border-border-strong text-foreground' },
  waiting: { variant: 'outline', Icon: HourglassIcon, ring: 'bg-muted text-muted-foreground' },
  problem: {
    variant: 'destructive',
    Icon: CircleAlertIcon,
    ring: 'bg-destructive text-destructive-foreground',
  },
}

/**
 * "Your checklist" (E11.S1, TBX-05): what this person still has to do, each item with its
 * status in words, what it means in plain words and a link to the section that does it. Kept
 * live by `useReadiness`. The words are in `copy.ts`. The one next step is the Overview's
 * "Your next step" card, above this. Once everything is done (or the event has ended) the list
 * folds to one line (audit T-08); it opens again with a button.
 */
export function ReadinessChecklist({ teamId }: { teamId: string }) {
  const readiness = useReadiness(teamId, true)
  if (readiness.isPending) {
    return (
      <div aria-busy="true" className="grid gap-3 rounded-lg border bg-card p-5">
        <span role="status" className="sr-only">
          Loading your checklist…
        </span>
        <Skeleton className="h-4 w-28" />
        <Skeleton className="h-1.5 w-full" />
        {[0, 1, 2].map((i) => (
          <Skeleton key={i} className="h-10 w-full" />
        ))}
      </div>
    )
  }
  if (readiness.isError) {
    if (readiness.error instanceof ApiError && readiness.error.status === 404) {
      return <p className="text-muted-foreground">{CHECKLIST_COPY.membersOnly}</p>
    }
    return (
      <Alert
        variant="destructive"
        role="alert"
        icon
        title={CHECKLIST_COPY.error}
        action={
          <Button variant="outline" size="sm" onClick={() => void readiness.refetch()}>
            Try again
          </Button>
        }
      >
        <p>{errorMessage(readiness.error)}</p>
      </Alert>
    )
  }
  return <Checklist data={readiness.data} />
}

const ENV_DOT: Record<Readiness['environment'], Status> = {
  not_approved: 'idle',
  waiting: 'pending',
  setting_up: 'running',
  ready: 'success',
  problem: 'warning',
  closed: 'idle',
}

function Checklist({ data }: { data: Readiness }) {
  const progressId = useId()
  const listId = useId()
  const who = { isLeader: data.is_leader, isBuilder: data.role === 'builder' }
  const allDone = data.done === data.total
  const ended = data.environment === 'closed'
  const folds = allDone || ended
  const [opened, setOpened] = useState(false)
  // Unfolds by itself when something needs doing again.
  const open = !folds || opened
  return (
    <div className="grid gap-4" data-testid="readiness">
      {!folds && <p className="text-muted-foreground">{CHECKLIST_COPY.intro}</p>}

      <div className="grid gap-4 rounded-lg border bg-card p-4 sm:p-5">
        {/* Spoken when it changes: the count. */}
        <div aria-live="polite" className="grid gap-2">
          <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
            <p id={progressId} className="flex items-center gap-2 font-medium tabular-nums">
              {allDone && (
                <CheckIcon aria-hidden="true" className="size-4 text-success-subtle-foreground" />
              )}
              {data.done} of {data.total} done
            </p>
            <p className="flex items-center gap-2 text-sm">
              <StatusDot status={ENV_DOT[data.environment]} />
              <span className="text-muted-foreground">{CHECKLIST_COPY.environment}: </span>
              <span data-testid="environment">{ENVIRONMENT_LABELS[data.environment]}</span>
            </p>
          </div>
          <Progress
            value={data.done}
            max={data.total}
            size="sm"
            tone={allDone ? 'success' : 'default'}
            aria-labelledby={progressId}
          />
          {folds && (
            <p className="text-sm text-muted-foreground">
              {ended ? CHECKLIST_COPY.eventEnded : CHECKLIST_COPY.allDoneList}
            </p>
          )}
        </div>
        {folds && (
          <div>
            <Button
              variant="ghost"
              size="sm"
              aria-expanded={open}
              aria-controls={listId}
              onClick={() => {
                setOpened(!opened)
              }}
            >
              <ChevronDownIcon
                aria-hidden="true"
                className={cn('transition-transform', open && 'rotate-180')}
              />
              {open ? 'Hide the list' : `Show all ${String(data.total)} steps`}
            </Button>
          </div>
        )}
        <ol
          id={listId}
          hidden={!open}
          className="-mx-4 divide-y border-t sm:-mx-5"
          aria-label="Your checklist"
        >
          {data.items.map((item) => (
            <Item key={item.key} item={item} who={who} isNext={item.key === data.next_step} />
          ))}
        </ol>
      </div>
    </div>
  )
}

function Item({
  item,
  who,
  isNext,
}: {
  item: ReadinessItem
  who: { isLeader: boolean; isBuilder: boolean }
  isNext: boolean
}) {
  const look = STATUS_LOOK[item.status]
  const said = sentenceFor(item.key, item.reason, who)
  const done = item.status === 'done'
  return (
    <li
      className="grid grid-cols-[1.5rem_1fr] gap-x-3 gap-y-1 px-4 py-3 aria-[current=step]:bg-subtle sm:px-5"
      data-testid={`readiness-${item.key}`}
      data-status={item.status}
      aria-current={isNext ? 'step' : undefined}
    >
      <span
        aria-hidden="true"
        className={cn(
          'mt-0.5 flex size-6 items-center justify-center rounded-full [&_svg]:size-3.5',
          look.ring,
        )}
      >
        <look.Icon />
      </span>
      <div className="min-w-0 space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-medium">{ITEMS[item.key].title}</span>
          <Badge variant={look.variant}>{STATUS_LABELS[item.status]}</Badge>
        </div>
        <p className={cn('text-sm', done && 'text-muted-foreground')}>{said.text}</p>
        {!done && item.reason !== 'event_ended' && (
          <SectionLink to={said.section} wrapper="text-sm">
            {said.action}
          </SectionLink>
        )}
      </div>
    </li>
  )
}
