import {
  CheckIcon,
  CircleAlertIcon,
  CircleIcon,
  HourglassIcon,
  type LucideIcon,
} from 'lucide-react'
import { useId } from 'react'

import { ApiError } from '../../app/auth/session'
import { cn } from '../../components/cn'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { buttonVariants } from '../../components/ui/button-variants'
import { Progress } from '../../components/ui/progress'
import { SectionLink } from '../team-page/layout/SectionLink'
import { errorMessage } from '../teams/api'
import { useReadiness, type ItemStatus, type Readiness, type ReadinessItem } from './api'
import { CHECKLIST_COPY, ENVIRONMENT_LABELS, ITEMS, sentenceFor, STATUS_LABELS } from './copy'

const STATUS_LOOK: Record<
  ItemStatus,
  { variant: 'success' | 'info' | 'outline' | 'destructive'; Icon: LucideIcon; ring: string }
> = {
  done: { variant: 'success', Icon: CheckIcon, ring: 'bg-success text-success-foreground' },
  todo: { variant: 'info', Icon: CircleIcon, ring: 'border border-input text-foreground' },
  waiting: { variant: 'outline', Icon: HourglassIcon, ring: 'bg-muted text-muted-foreground' },
  problem: {
    variant: 'destructive',
    Icon: CircleAlertIcon,
    ring: 'bg-destructive text-destructive-foreground',
  },
}

const actionLink = cn(
  buttonVariants({ size: 'sm' }),
  'h-auto min-h-9 py-2 text-left whitespace-normal no-underline',
)

/**
 * "Your checklist" (E11.S1, TBX-05): what this person still has to do, each item with its
 * status, the next action in plain words and a link to the section that does it. Kept live by
 * `useReadiness`. The words are in `copy.ts`.
 */
export function ReadinessChecklist({ teamId }: { teamId: string }) {
  const readiness = useReadiness(teamId, true)
  if (readiness.isPending) {
    return (
      <p role="status" className="text-muted-foreground">
        Loading your checklist…
      </p>
    )
  }
  if (readiness.isError) {
    if (readiness.error instanceof ApiError && readiness.error.status === 404) {
      return <p className="text-muted-foreground">{CHECKLIST_COPY.membersOnly}</p>
    }
    return (
      <Alert variant="destructive" role="alert">
        <AlertTitle>{CHECKLIST_COPY.error}</AlertTitle>
        <AlertDescription>
          <p>{errorMessage(readiness.error)}</p>
          <div>
            <Button variant="outline" size="sm" onClick={() => void readiness.refetch()}>
              Try again
            </Button>
          </div>
        </AlertDescription>
      </Alert>
    )
  }
  return <Checklist data={readiness.data} />
}

function Checklist({ data }: { data: Readiness }) {
  const progressId = useId()
  const who = { isLeader: data.is_leader, isBuilder: data.role === 'builder' }
  const next = data.items.find((i) => i.key === data.next_step)
  const allDone = data.done === data.total
  const ended = data.environment === 'closed'
  return (
    <div className="space-y-6" data-testid="readiness">
      <p className="text-muted-foreground">{CHECKLIST_COPY.intro}</p>

      {/* Spoken when it changes: the count and the next step. */}
      <div aria-live="polite" className="space-y-4">
        <div className="space-y-2">
          <p id={progressId} className="font-medium">
            {data.done} of {data.total} done
          </p>
          <Progress value={data.done} max={data.total} aria-labelledby={progressId} />
        </div>
        {next ? (
          <NextStep item={next} who={who} />
        ) : ended ? (
          <p className="rounded-lg border bg-card p-4">{CHECKLIST_COPY.eventEnded}</p>
        ) : allDone ? (
          <div className="rounded-lg border border-l-4 border-l-success bg-card p-4">
            <p className="font-semibold">{CHECKLIST_COPY.allDone}</p>
            <p>{CHECKLIST_COPY.allDoneBody}</p>
          </div>
        ) : (
          <p className="rounded-lg border bg-card p-4">{CHECKLIST_COPY.nothingToDo}</p>
        )}
      </div>

      <p className="text-sm">
        <span className="text-muted-foreground">{CHECKLIST_COPY.environment}: </span>
        <span data-testid="environment">{ENVIRONMENT_LABELS[data.environment]}</span>
      </p>

      <ol className="divide-y rounded-lg border bg-card" aria-label="Your checklist">
        {data.items.map((item) => (
          <Item key={item.key} item={item} who={who} isNext={item.key === data.next_step} />
        ))}
      </ol>
    </div>
  )
}

function NextStep({
  item,
  who,
}: {
  item: ReadinessItem
  who: { isLeader: boolean; isBuilder: boolean }
}) {
  const said = sentenceFor(item.key, item.reason, who)
  return (
    <div
      className="space-y-2 rounded-lg border border-l-4 border-l-accent bg-card p-4"
      data-testid="next-step"
    >
      <p className="text-sm font-medium text-muted-foreground">{CHECKLIST_COPY.nextStep}</p>
      <h3 className="text-lg font-semibold">{ITEMS[item.key].title}</h3>
      <p>{said.text}</p>
      <SectionLink to={said.section} className={actionLink}>
        {said.action}
      </SectionLink>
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
      className="grid grid-cols-[1.5rem_1fr] gap-x-3 gap-y-1 p-4"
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
