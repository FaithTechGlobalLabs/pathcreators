import {
  CircleCheckIcon,
  ClockIcon,
  ExternalLinkIcon,
  LockIcon,
  PencilIcon,
  TriangleAlertIcon,
} from 'lucide-react'
import {
  useEffect,
  useRef,
  useState,
  type ComponentType,
  type ReactNode,
  type RefObject,
} from 'react'
import { Link, useParams, useSearchParams } from 'react-router'

import { ApiError } from '../../app/auth/session'
import { NotFoundState } from '../../app/NotFound'
import { cn } from '../../components/cn'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { ErrorState } from '../../components/ui/error-state'
import { FocusedLayout } from '../../components/ui/focused-layout'
import { Skeleton } from '../../components/ui/skeleton'
import { Stepper } from '../../components/ui/stepper'
import { StickyActionBar } from '../../components/ui/sticky-action-bar'
import { focusRing } from '../../components/ui/styles'
import { formatWhen, linkClass } from '../teams/format'
import { errorMessage, useMyIntake, useProject, type MyIntake } from './api'
import { isFlagged } from './device'
import { DeviceFlag } from './DeviceFlag'
import { GitHubAvatar, GitHubStep } from './GitHubStep'
import { MISSING_LABELS, roleLabels, skillLabel } from './labels'
import { AboutStep, DeviceStep, NeedsStep, type StepProps } from './StepForms'
import {
  minutesLeft,
  reachableUpTo,
  resumeStep,
  stepFromParam,
  stepStates,
  stepsFor,
  type StepDef,
  type StepId,
} from './steps'

const STEP_COMPONENTS: Record<Exclude<StepId, 'review'>, ComponentType<StepProps>> = {
  about: AboutStep,
  device: DeviceStep,
  github: GitHubStep,
  needs: NeedsStep,
}

const DOCKER_URL = 'https://docs.docker.com/get-docker/'

/**
 * /teams/:teamId/intake: the member's intake, one short step at a time (INT-01), plus the
 * project summary for the leader (INT-03), in a focused layout with a stepper (audit E-05/E-06).
 * Each step saves when you continue, so you can stop and come back: the wizard reopens at the
 * first step still missing an answer. The step is in the address (`?step=github`), so the
 * browser's back button works; `?step=done` is the finish screen.
 */
export function IntakeWizard() {
  const { teamId = '' } = useParams()
  const intake = useMyIntake(teamId)
  const back = (
    <Link
      to={`/teams/${teamId}`}
      className={cn('rounded-sm text-muted-foreground hover:text-foreground', focusRing)}
    >
      <span aria-hidden="true">‹ </span>Back to your team page
    </Link>
  )

  if (intake.isPending) {
    return (
      <FocusedLayout back={back} className="max-w-2xl">
        <div className="grid gap-6" aria-busy="true">
          <h1 className="sr-only">Your intake</h1>
          <p role="status" className="sr-only">
            Loading your answers…
          </p>
          <Skeleton className="h-7 w-2/3" />
          <Skeleton className="h-8 w-full" />
          <Skeleton className="h-6 w-1/3" />
          <Skeleton className="h-48 rounded-lg" />
        </div>
      </FocusedLayout>
    )
  }
  if (intake.isError) {
    const missing = intake.error instanceof ApiError && intake.error.status === 404
    if (missing) {
      return (
        <NotFoundState
          title="You’re not on this team, so there’s no intake to fill in."
          reason="Ask your team leader to invite you, using the email address you signed in with."
          backTo="/teams"
          backLabel="Go to your teams"
        />
      )
    }
    return (
      <FocusedLayout back={back} className="max-w-2xl">
        <ErrorState
          title={errorMessage(intake.error)}
          primaryAction={
            <Button variant="outline" onClick={() => void intake.refetch()}>
              Try again
            </Button>
          }
          className="py-0 sm:py-0"
        />
      </FocusedLayout>
    )
  }
  return <Wizard teamId={teamId} intake={intake.data} back={back} />
}

function Wizard({ teamId, intake, back }: { teamId: string; intake: MyIntake; back: ReactNode }) {
  const [params, setParams] = useSearchParams()
  const steps = stepsFor(intake)
  const requested = params.get('step')
  const finished = requested === 'done' && intake.missing.length === 0
  const asked = stepFromParam(requested, steps)
  const current: StepId = intake.editable && asked ? asked : resumeStep(intake, steps)
  const index = Math.max(
    0,
    steps.findIndex((s) => s.id === current),
  )
  const step = steps[index] ?? steps[steps.length - 1]
  const headingRef = useRef<HTMLHeadingElement>(null)
  const moved = useRef(false)
  // The furthest step reached in this visit: you can jump back to it, but it isn't "done" for
  // that (#13, #30): the states come from the answers alone, so a reload changes nothing.
  const position = finished ? steps.length : index
  const [furthest, setFurthest] = useState(position)
  if (position > furthest) setFurthest(position)
  const states = stepStates(intake, steps, position)
  const reachable = reachableUpTo(intake, steps, Math.max(furthest, position))
  const minutes = minutesLeft(states, steps)

  // After moving between steps, put keyboard and screen-reader focus on the new step's heading.
  useEffect(() => {
    if (moved.current) headingRef.current?.focus()
  }, [current, finished])

  const goTo = (id: StepId | 'done') => {
    moved.current = true
    setParams({ step: id })
  }
  const next = steps[index + 1]
  const previous = steps[index - 1]
  const Step = current === 'review' ? null : STEP_COMPONENTS[current]

  return (
    <FocusedLayout back={back} className="max-w-2xl gap-6 pt-2 pb-0 sm:pt-8 sm:pb-0">
      <header className="grid gap-4">
        <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
          <div className="grid gap-1">
            <h1 className="type-h2 max-sm:type-h3">Your intake for {intake.team_name}</h1>
            <p className="text-sm text-muted-foreground max-sm:hidden">
              {intake.event_name} starts {formatWhen(intake.event_starts_at, intake.event_timezone)}
              . We save each step as you go.
            </p>
          </div>
          {intake.editable && !finished && (
            <p className="flex items-center gap-1.5 text-sm text-muted-foreground">
              <ClockIcon aria-hidden="true" className="size-4" />
              {minutes === 0 ? 'Just the review left' : `About ${String(minutes)} min left`}
            </p>
          )}
        </div>
        {intake.editable && (
          <Stepper
            label="Intake steps"
            steps={steps.map((s, i) => ({
              id: s.id,
              label: s.label,
              state: states[i],
              reachable: i <= reachable,
            }))}
            current={finished ? steps.length - 1 : index}
            onStepClick={(i) => {
              const target = steps[i]
              if (target) goTo(target.id)
            }}
          />
        )}
      </header>

      {!intake.editable && <ClosedNotice intake={intake} />}

      {finished ? (
        <Done teamId={teamId} intake={intake} headingRef={headingRef} onEdit={goTo} />
      ) : (
        <div className="grid gap-6">
          <h2
            ref={headingRef}
            tabIndex={-1}
            className="type-h1 rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring max-sm:type-h2"
          >
            {step?.title}
          </h2>
          {Step ? (
            <Step
              key={current}
              teamId={teamId}
              intake={intake}
              onNext={() => {
                if (next) goTo(next.id)
              }}
              onBack={
                previous
                  ? () => {
                      goTo(previous.id)
                    }
                  : undefined
              }
            />
          ) : (
            <Review
              teamId={teamId}
              intake={intake}
              steps={steps}
              onEdit={goTo}
              onFinish={() => {
                goTo('done')
              }}
              onBack={
                previous && intake.editable
                  ? () => {
                      goTo(previous.id)
                    }
                  : undefined
              }
            />
          )}
        </div>
      )}
    </FocusedLayout>
  )
}

/** Why the answers can't change: the event started, or the team withdrew. */
function ClosedNotice({ intake }: { intake: MyIntake }) {
  const started = intake.closed_because !== 'team_not_open'
  return (
    <p className="flex items-start gap-2 rounded-lg border bg-subtle px-4 py-3 text-sm">
      <LockIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
      <span>
        <span className="font-medium">
          {started
            ? `${intake.event_name} has started, so your answers can’t change.`
            : `Your team is no longer taking part in ${intake.event_name}, so your answers can’t change.`}
        </span>{' '}
        <span className="text-muted-foreground">
          {started
            ? 'Ask an organiser if something needs fixing.'
            : 'Ask an organiser if you think this is a mistake.'}
        </span>
      </span>
    </p>
  )
}

interface Row {
  step: StepId
  label: string
  values: ReactNode[]
  missing: boolean
  media?: ReactNode
}

/**
 * A summary list (GOV.UK / Stripe): one row per step, one "Edit" each, "Answer" in warning
 * tone where something is missing (audit E-09). Finish when it's all in.
 */
function Review({
  teamId,
  intake,
  steps,
  onEdit,
  onFinish,
  onBack,
}: {
  teamId: string
  intake: MyIntake
  steps: StepDef[]
  onEdit: (step: StepId) => void
  onFinish: () => void
  onBack?: () => void
}) {
  const project = useProject(teamId, intake.is_leader)
  const { answers } = intake
  const missing = intake.missing.map((field) => MISSING_LABELS[field] ?? field)
  const attention = intake.attention.map((field) => MISSING_LABELS[field] ?? field)
  const lacks = (id: StepId) =>
    steps.find((s) => s.id === id)?.fields.some((f) => intake.missing.includes(f)) ?? false
  const github = answers.github
  const notYet = <span className="text-warning-subtle-foreground">Not answered yet</span>
  const rows: Row[] = [
    {
      step: 'about',
      label: 'About you',
      values:
        !answers.skill_level && answers.roles.length === 0
          ? [notYet]
          : [
              skillLabel(answers.skill_level) ?? notYet,
              roleLabels(answers.roles).join(', ') || notYet,
            ],
      missing: lacks('about'),
    },
    {
      step: 'device',
      label: 'Your laptop',
      values: [answers.device?.label ?? (intake.is_builder ? notYet : 'Skipped')],
      missing: lacks('device'),
    },
    {
      step: 'github',
      label: 'Your GitHub username',
      values: [
        github
          ? github.verified
            ? github.username
            : github.state === 'pending_confirmation'
              ? `${github.username} (please confirm it’s yours)`
              : `${github.username} (not checked with GitHub yet)`
          : intake.is_builder
            ? notYet
            : 'Skipped',
      ],
      media: github ? <GitHubAvatar account={github} size={24} /> : undefined,
      missing: lacks('github'),
    },
  ]
  if (intake.is_leader) {
    rows.push({
      step: 'needs',
      label: 'Your team’s project',
      values: [
        project.data?.summary ?? <span className="text-muted-foreground">Not added yet</span>,
      ],
      missing: false,
    })
  }
  rows.push({
    step: 'needs',
    label: 'Anything we should know',
    values: [answers.needs ?? <span className="text-muted-foreground">Nothing added</span>],
    missing: false,
  })
  const firstMissing = rows.find((r) => r.missing)?.step

  return (
    <div className="grid gap-6">
      {missing.length === 0 ? (
        <p role="status" className="flex items-start gap-2 text-sm">
          <CircleCheckIcon
            aria-hidden="true"
            className="mt-0.5 size-4 shrink-0 text-success-subtle-foreground"
          />
          <span>
            Your intake is complete. Thank you.
            {intake.editable && ' You can change your answers until the event starts.'}
          </span>
        </p>
      ) : (
        <p
          role="status"
          className="flex items-start gap-2 rounded-lg border border-warning-border bg-warning-subtle px-4 py-3 text-sm text-warning-subtle-foreground"
        >
          <TriangleAlertIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
          <span>
            Not quite ready: {missing.length} {missing.length === 1 ? 'answer' : 'answers'} still{' '}
            {missing.length === 1 ? 'needs' : 'need'} attention. Still needed: {missing.join(', ')}.
          </span>
        </p>
      )}
      {attention.length > 0 && (
        <Alert variant="info">
          <AlertTitle>Worth another look: {attention.join(', ')}.</AlertTitle>
          {intake.editable && (
            <AlertDescription>
              <p>It’s saved and doesn’t hold anything up. Open the step to check it with GitHub.</p>
            </AlertDescription>
          )}
        </Alert>
      )}
      <DeviceFlag device={answers.device} isBuilder={intake.is_builder} />
      <dl className="grid divide-y rounded-lg border bg-card">
        {rows.map((row) => (
          <div
            key={row.label}
            className="grid gap-1 px-4 py-3 sm:grid-cols-[11rem_1fr_auto] sm:items-start sm:gap-4"
          >
            <dt className="text-sm text-muted-foreground">{row.label}</dt>
            <dd className="flex min-w-0 items-start gap-2 text-sm">
              {row.media}
              <span className="grid min-w-0 gap-0.5">
                {row.values.map((value, i) => (
                  <span key={i} className="break-words whitespace-pre-line">
                    {value}
                  </span>
                ))}
              </span>
            </dd>
            {intake.editable && (
              <dd className="sm:text-right">
                <Button
                  variant={row.missing ? 'outline' : 'ghost'}
                  size="sm"
                  className={cn(
                    '-my-1 max-sm:-ml-3',
                    row.missing && 'border-warning-border text-warning-subtle-foreground',
                  )}
                  aria-label={`${row.missing ? 'Answer' : 'Edit'}: ${row.label}`}
                  onClick={() => {
                    onEdit(row.step)
                  }}
                >
                  {row.missing ? (
                    'Answer'
                  ) : (
                    <>
                      <PencilIcon aria-hidden="true" />
                      Edit
                    </>
                  )}
                </Button>
              </dd>
            )}
          </div>
        ))}
      </dl>
      {intake.editable ? (
        <StickyActionBar
          width="narrow"
          className="mt-0"
          message={missing.length === 0 ? 'All answers in' : 'You can finish this later'}
        >
          {onBack && (
            <Button type="button" variant="outline" onClick={onBack} className="max-sm:h-11">
              Back
            </Button>
          )}
          {firstMissing ? (
            <Button
              className="max-sm:h-11"
              onClick={() => {
                onEdit(firstMissing)
              }}
            >
              Answer what’s missing
            </Button>
          ) : (
            <Button className="max-sm:h-11" onClick={onFinish}>
              Finish
            </Button>
          )}
        </StickyActionBar>
      ) : (
        <div>
          <Button asChild>
            <Link to={`/teams/${teamId}`}>Go to your team page</Link>
          </Button>
        </div>
      )}
    </div>
  )
}

/** The finish screen: done, and what happens next (audit E-09). */
function Done({
  teamId,
  intake,
  headingRef,
  onEdit,
}: {
  teamId: string
  intake: MyIntake
  headingRef: RefObject<HTMLHeadingElement | null>
  onEdit: (step: StepId) => void
}) {
  const device = intake.answers.device
  const builder = intake.is_builder
  const laptopOk = builder && device && !isFlagged(device)
  const nextSteps: { title: string; body: ReactNode }[] = []
  if (laptopOk) {
    nextSteps.push({
      title: 'Install Docker at home',
      body: (
        <>
          It runs your team’s app on your laptop. It’s a big download, so don’t leave it for the
          event’s Wi-Fi.{' '}
          <a href={DOCKER_URL} target="_blank" rel="noreferrer" className={linkClass}>
            Get Docker
            <ExternalLinkIcon className="ml-1 inline size-3.5" aria-hidden="true" />
            <span className="sr-only"> (opens in a new tab)</span>
          </a>
        </>
      ),
    })
  }
  if (builder) {
    nextSteps.push({
      title: 'Set up Creator when your team is approved',
      body: 'Your team page shows how, step by step, once an organiser approves the team.',
    })
  }
  // A participant was told they don't need a laptop: don't ask them to bring one now (#13).
  nextSteps.push(
    builder
      ? {
          title: 'Bring your laptop and charger on the night',
          body: 'Everything else, your repository, your board and your app, is on your team page.',
        }
      : {
          title: 'Come along on the night',
          body: 'You don’t need a laptop. Your board, design inspiration and your team’s app are all on your team page, and work on a phone too.',
        },
  )
  return (
    <section aria-labelledby="done-heading" className="grid gap-6" data-testid="intake-done">
      <div className="grid justify-items-start gap-3">
        <span
          aria-hidden="true"
          className="flex size-12 items-center justify-center rounded-full bg-success-subtle text-success-subtle-foreground"
        >
          <CircleCheckIcon className="size-6" />
        </span>
        <h2
          id="done-heading"
          ref={headingRef}
          tabIndex={-1}
          className="type-h1 rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          You’re all set
        </h2>
        <p className="text-muted-foreground">
          Thank you. Your team leader and the organisers can see your answers. You can change them
          until {intake.event_name} starts.
        </p>
      </div>
      <div className="grid gap-3">
        <h3 className="type-h3">What happens next</h3>
        <ol className="grid gap-3">
          {nextSteps.map((item, i) => (
            <li key={item.title} className="flex gap-3 rounded-lg border bg-card p-4">
              <span
                aria-hidden="true"
                className="flex size-6 shrink-0 items-center justify-center rounded-full border text-xs font-semibold tabular-nums"
              >
                {i + 1}
              </span>
              <span className="grid gap-1 text-sm">
                <span className="font-medium">{item.title}</span>
                <span className="text-muted-foreground">{item.body}</span>
              </span>
            </li>
          ))}
        </ol>
      </div>
      <div className="flex flex-col gap-2 sm:flex-row">
        <Button asChild size="lg">
          <Link to={`/teams/${teamId}`}>Go to your team page</Link>
        </Button>
        <Button
          variant="ghost"
          size="lg"
          onClick={() => {
            onEdit('review')
          }}
        >
          Check your answers again
        </Button>
      </div>
    </section>
  )
}
