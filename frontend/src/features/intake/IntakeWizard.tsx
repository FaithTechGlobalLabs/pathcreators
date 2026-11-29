import { useEffect, useRef, type ComponentType, type ReactNode } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'

import { ApiError } from '../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { Progress } from '../../components/ui/progress'
import { formatWhen, linkClass } from '../teams/format'
import { errorMessage, useMyIntake, useProject, type MyIntake } from './api'
import { DeviceFlag } from './DeviceFlag'
import { GitHubAvatar, GitHubStep } from './GitHubStep'
import { MISSING_LABELS, roleLabels, skillLabel } from './labels'
import {
  DeviceStep,
  NeedsStep,
  ProjectStep,
  RolesStep,
  SkillStep,
  type StepProps,
} from './StepForms'
import { isStepId, resumeStep, stepsFor, type StepId } from './steps'

const STEP_COMPONENTS: Record<Exclude<StepId, 'review'>, ComponentType<StepProps>> = {
  skill: SkillStep,
  roles: RolesStep,
  device: DeviceStep,
  github: GitHubStep,
  needs: NeedsStep,
  project: ProjectStep,
}

/**
 * /teams/:teamId/intake: the member's intake, one short step at a time (INT-01), plus the
 * project summary for the leader (INT-03). Each step saves when you continue, so you can stop
 * and come back: the wizard reopens at the first step still missing an answer.
 * The step is in the address (`?step=roles`), so the browser's back button works.
 */
export function IntakeWizard() {
  const { teamId = '' } = useParams()
  const intake = useMyIntake(teamId)
  const back = (
    <Link to={`/teams/${teamId}`} className={linkClass}>
      Back to your team page
    </Link>
  )

  if (intake.isPending) {
    return (
      <div className="space-y-4">
        <h1 className="text-2xl">Your intake</h1>
        <p role="status" className="text-muted-foreground">
          Loading your answers…
        </p>
      </div>
    )
  }
  if (intake.isError) {
    const missing = intake.error instanceof ApiError && intake.error.status === 404
    return (
      <div className="space-y-4">
        <h1 className="text-2xl">Your intake</h1>
        <Alert variant="destructive" role="alert">
          <AlertTitle>
            {missing
              ? 'You’re not on this team, so there’s no intake to fill in.'
              : errorMessage(intake.error)}
          </AlertTitle>
          <AlertDescription>
            {missing ? (
              <p>Ask your team leader to invite you, using the email address you signed in with.</p>
            ) : (
              <div>
                <Button variant="outline" size="sm" onClick={() => void intake.refetch()}>
                  Try again
                </Button>
              </div>
            )}
          </AlertDescription>
        </Alert>
        <p>{back}</p>
      </div>
    )
  }
  return <Wizard teamId={teamId} intake={intake.data} back={back} />
}

function Wizard({ teamId, intake, back }: { teamId: string; intake: MyIntake; back: ReactNode }) {
  const [params, setParams] = useSearchParams()
  const steps = stepsFor(intake)
  const requested = params.get('step')
  const current: StepId =
    intake.editable && isStepId(requested, steps) ? requested : resumeStep(intake, steps)
  const index = Math.max(
    0,
    steps.findIndex((s) => s.id === current),
  )
  const step = steps[index] ?? steps[steps.length - 1]
  const headingRef = useRef<HTMLHeadingElement>(null)
  const moved = useRef(false)

  // After moving between steps, put keyboard and screen-reader focus on the new step's heading.
  useEffect(() => {
    if (moved.current) headingRef.current?.focus()
  }, [current])

  const goTo = (id: StepId) => {
    moved.current = true
    setParams({ step: id })
  }
  const next = steps[index + 1]
  const previous = steps[index - 1]
  const Step = current === 'review' ? null : STEP_COMPONENTS[current]

  return (
    <section className="max-w-2xl space-y-6">
      <p>{back}</p>
      <div className="space-y-2">
        <h1 className="text-2xl">Your intake for {intake.team_name}</h1>
        <p className="text-muted-foreground">
          {intake.event_name} starts {formatWhen(intake.event_starts_at, intake.event_timezone)}.
          Your answers help your team and the event managers get ready for you. We save each step as
          you go, so you can stop and come back later.
        </p>
      </div>
      {!intake.editable && <ClosedNotice intake={intake} />}
      {intake.editable && step && (
        <div className="space-y-2">
          <p id="intake-progress" className="text-sm font-medium">
            Step {index + 1} of {steps.length}: {step.title}
          </p>
          <Progress aria-labelledby="intake-progress" value={index + 1} max={steps.length} />
        </div>
      )}
      <div className="space-y-4">
        <h2 ref={headingRef} tabIndex={-1} className="text-xl font-semibold outline-none">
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
            onChange={goTo}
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
    </section>
  )
}

/** Why the answers can't change: the event started, or the team withdrew. */
function ClosedNotice({ intake }: { intake: MyIntake }) {
  const started = intake.closed_because !== 'team_not_open'
  return (
    <Alert variant="info">
      <AlertTitle>
        {started
          ? `${intake.event_name} has started, so your answers can’t change.`
          : `Your team is no longer taking part in ${intake.event_name}, so your answers can’t change.`}
      </AlertTitle>
      <AlertDescription>
        <p>
          {started
            ? 'Ask your event manager if something needs fixing.'
            : 'Ask your event manager if you think this is a mistake.'}
        </p>
      </AlertDescription>
    </Alert>
  )
}

function Review({
  teamId,
  intake,
  onChange,
  onBack,
}: {
  teamId: string
  intake: MyIntake
  onChange: (step: StepId) => void
  onBack?: () => void
}) {
  const navigate = useNavigate()
  const project = useProject(teamId, intake.is_leader)
  const { answers } = intake
  const missing = intake.missing.map((field) => MISSING_LABELS[field] ?? field)
  const attention = intake.attention.map((field) => MISSING_LABELS[field] ?? field)
  const github = answers.github
  const rows: { step: StepId; label: string; value: string; media?: ReactNode }[] = [
    {
      step: 'skill',
      label: 'Your experience',
      value: skillLabel(answers.skill_level) ?? 'Not answered yet',
    },
    {
      step: 'roles',
      label: 'What you’d like to work on',
      value: roleLabels(answers.roles).join(', ') || 'Not answered yet',
    },
    {
      step: 'device',
      label: 'Your laptop',
      value: answers.device?.label ?? (intake.is_builder ? 'Not answered yet' : 'Skipped'),
    },
    {
      step: 'github',
      label: 'Your GitHub username',
      value: github
        ? github.verified
          ? github.username
          : github.state === 'pending_confirmation'
            ? `${github.username} (please confirm it’s yours)`
            : `${github.username} (not checked with GitHub yet)`
        : intake.is_builder
          ? 'Not answered yet'
          : 'Skipped',
      media: github ? <GitHubAvatar account={github} size={32} /> : undefined,
    },
    { step: 'needs', label: 'Anything we should know', value: answers.needs ?? 'Nothing added' },
  ]
  if (intake.is_leader) {
    rows.push({
      step: 'project',
      label: 'Your team’s project',
      value: project.data?.summary ?? 'Not added yet',
    })
  }

  return (
    <div className="grid gap-6">
      {missing.length === 0 ? (
        <Alert variant="success">
          <AlertTitle>Your intake is complete. Thank you.</AlertTitle>
          {intake.editable && (
            <AlertDescription>
              <p>You can change your answers until the event starts.</p>
            </AlertDescription>
          )}
        </Alert>
      ) : (
        <Alert variant="warning">
          <AlertTitle>
            Not quite ready: {missing.length} {missing.length === 1 ? 'answer' : 'answers'} still{' '}
            {missing.length === 1 ? 'needs' : 'need'} attention.
          </AlertTitle>
          <AlertDescription>
            <p>Still needed: {missing.join(', ')}.</p>
          </AlertDescription>
        </Alert>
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
      <dl className="grid gap-3">
        {rows.map((row) => (
          <div key={row.step} className="grid gap-1 rounded-lg border bg-card p-4">
            <dt className="text-sm font-medium text-muted-foreground">{row.label}</dt>
            <dd className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
              <span className="flex items-center gap-2">
                {row.media}
                <span className="break-words whitespace-pre-line">{row.value}</span>
              </span>
              {intake.editable && (
                <Button
                  variant="outline"
                  size="sm"
                  className="shrink-0"
                  aria-label={`Change: ${row.label}`}
                  onClick={() => {
                    onChange(row.step)
                  }}
                >
                  Change
                </Button>
              )}
            </dd>
          </div>
        ))}
      </dl>
      <div className="flex flex-col-reverse gap-3 sm:flex-row sm:items-center">
        {onBack && (
          <Button type="button" variant="outline" onClick={onBack}>
            Back
          </Button>
        )}
        <Button onClick={() => void navigate(`/teams/${teamId}`)}>Go to your team page</Button>
      </div>
    </div>
  )
}
