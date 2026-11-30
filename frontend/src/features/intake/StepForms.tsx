import { useQueryClient } from '@tanstack/react-query'
import { LockIcon } from 'lucide-react'
import { useState, type ReactNode, type SyntheticEvent } from 'react'

import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { FormField } from '../../components/ui/form-field'
import { Textarea } from '../../components/ui/textarea'
import {
  errorMessage,
  saveIntake,
  saveProject,
  useDevices,
  useProject,
  type IntakePatch,
  type IntakeRole,
  type MyIntake,
  type SkillLevel,
} from './api'
import { CheckboxChoices, RadioChoices } from './ChoiceList'
import { linkClass } from '../teams/format'
import { DeviceFlag } from './DeviceFlag'
import { ROLES, SKILL_LEVELS } from './labels'

const NEEDS_MAX = 1000
const SUMMARY_MAX = 2000

export interface StepProps {
  teamId: string
  intake: MyIntake
  /** Go to the next step (after saving). */
  onNext: () => void
  /** Go to the previous step, if there is one. */
  onBack?: () => void
}

/** Save (when something changed), then move on; keep the answers and say what failed if not. */
function useStepSave(onNext: () => void) {
  const [pending, setPending] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const run = async (save: (() => Promise<unknown>) | null) => {
    setProblem(null)
    setPending(true)
    try {
      if (save) await save()
      setPending(false)
      onNext()
    } catch (error) {
      setPending(false)
      setProblem(errorMessage(error))
    }
  }
  return { pending, problem, run }
}

/** The form around a step: its fields, a problem if saving failed, and Back / continue. */
export function StepFrame({
  onSubmit,
  onBack,
  pending,
  problem,
  submitLabel = 'Save and continue',
  children,
}: {
  onSubmit: () => void
  onBack?: () => void
  pending: boolean
  problem: string | null
  submitLabel?: string
  children: ReactNode
}) {
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault()
    onSubmit()
  }
  return (
    <form className="grid gap-6" noValidate onSubmit={submit}>
      {children}
      {problem && (
        <Alert variant="destructive" role="alert">
          <AlertTitle>We couldn’t save this step.</AlertTitle>
          <AlertDescription>
            <p>{problem}</p>
          </AlertDescription>
        </Alert>
      )}
      {/* Back, then continue: stacked in the same order on phones as Tab takes them. While
          saving, the buttons are busy rather than disabled, so focus stays on the one pressed
          (and comes back to it with the reason if the save fails). */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        {onBack && (
          <Button type="button" variant="outline" onClick={onBack} busy={pending}>
            Back
          </Button>
        )}
        <Button type="submit" busy={pending}>
          {pending ? 'Saving…' : submitLabel}
        </Button>
      </div>
    </form>
  )
}

function sameList(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((v) => b.includes(v))
}

export function SkillStep({ teamId, intake, onNext, onBack }: StepProps) {
  const client = useQueryClient()
  const saved = intake.answers.skill_level ?? null
  const [value, setValue] = useState<SkillLevel | null>(saved)
  const [error, setError] = useState<string | undefined>()
  const { pending, problem, run } = useStepSave(onNext)
  return (
    <StepFrame
      pending={pending}
      problem={problem}
      onBack={onBack}
      onSubmit={() => {
        if (!value) {
          setError('Pick the one that fits you best. There’s no wrong answer.')
          return
        }
        setError(undefined)
        void run(value === saved ? null : () => saveIntake(client, teamId, { skill_level: value }))
      }}
    >
      <RadioChoices
        name="skill_level"
        legend="How much have you built before?"
        description="This helps your team share the work, and helps Creator explain things at the right level."
        required
        choices={SKILL_LEVELS}
        value={value}
        error={error}
        onChange={(v) => {
          setValue(v)
          setError(undefined)
        }}
      />
    </StepFrame>
  )
}

export function RolesStep({ teamId, intake, onNext, onBack }: StepProps) {
  const client = useQueryClient()
  const saved = intake.answers.roles
  const [value, setValue] = useState<IntakeRole[]>(saved)
  const [error, setError] = useState<string | undefined>()
  const { pending, problem, run } = useStepSave(onNext)
  return (
    <StepFrame
      pending={pending}
      problem={problem}
      onBack={onBack}
      onSubmit={() => {
        if (value.length === 0) {
          setError('Pick at least one. You can try something new on the night.')
          return
        }
        setError(undefined)
        void run(sameList(value, saved) ? null : () => saveIntake(client, teamId, { roles: value }))
      }}
    >
      <CheckboxChoices
        legend="What would you like to work on?"
        description="Pick as many as you like. It helps your team leader share out the work."
        required
        choices={ROLES}
        value={value}
        error={error}
        onChange={(v) => {
          setValue(v)
          setError(undefined)
        }}
      />
    </StepFrame>
  )
}

export function DeviceStep({ teamId, intake, onNext, onBack }: StepProps) {
  const client = useQueryClient()
  const devices = useDevices()
  const saved = intake.answers.device?.id ?? null
  // A saved device that has left the list counts as missing: ask again instead of keeping it.
  const retired = saved !== null && intake.missing.includes('device_os')
  const [value, setValue] = useState<string | null>(retired ? null : saved)
  const [error, setError] = useState<string | undefined>()
  const { pending, problem, run } = useStepSave(onNext)
  const options = devices.data?.options ?? []
  const chosen = options.find((o) => o.id === value) ?? intake.answers.device
  const builder = intake.is_builder

  if (devices.isPending) {
    return (
      <p role="status" className="text-muted-foreground">
        Loading the list of laptops…
      </p>
    )
  }
  if (devices.isError) {
    return (
      <Alert variant="destructive" role="alert">
        <AlertTitle>{errorMessage(devices.error)}</AlertTitle>
        <AlertDescription>
          <div>
            <Button variant="outline" size="sm" onClick={() => void devices.refetch()}>
              Try again
            </Button>
          </div>
        </AlertDescription>
      </Alert>
    )
  }
  return (
    <StepFrame
      pending={pending}
      problem={problem}
      onBack={onBack}
      submitLabel={!builder && !value ? 'Skip this step' : 'Save and continue'}
      onSubmit={() => {
        if (builder && !value) {
          setError('Pick the laptop you’ll bring, or “I’m not sure”.')
          return
        }
        setError(undefined)
        void run(value === saved ? null : () => saveIntake(client, teamId, { device_os: value }))
      }}
    >
      <RadioChoices
        name="device_os"
        legend="Which laptop will you bring?"
        description={
          builder
            ? 'Creator, your AI pair-builder, runs on your own laptop. Tell us which one you’ll bring, so we can help before the event if it won’t work.'
            : 'You’re joining as a participant, so you don’t need a laptop that runs Creator. If you’ll bring one, tell us which. You can skip this step.'
        }
        required={builder}
        choices={options.map((o) => ({ value: o.id, label: o.label, hint: o.hint }))}
        value={value}
        error={error}
        onChange={(v) => {
          setValue(v)
          setError(undefined)
        }}
      />
      {retired && !value && (
        <Alert variant="info">
          <AlertTitle>Our list of laptops changed since you answered.</AlertTitle>
          <AlertDescription>
            <p>{builder ? 'Pick yours again.' : 'Pick yours again, or skip this step.'}</p>
          </AlertDescription>
        </Alert>
      )}
      {value && <DeviceFlag device={chosen} isBuilder={builder} />}
      {builder && value && chosen?.support !== 'unsupported' && (
        <Alert variant="info" data-testid="docker-note">
          <AlertTitle>Before the event: install Docker</AlertTitle>
          <AlertDescription>
            <p>
              Install Docker Desktop (Mac or Windows) or Docker Engine (Linux) on this laptop. It
              runs your team&rsquo;s app on your laptop, so you can try each change before it goes
              live. It&rsquo;s a big download, so do it at home, not on the event&rsquo;s Wi-Fi:{' '}
              <a
                href="https://docs.docker.com/get-docker/"
                target="_blank"
                rel="noreferrer"
                className={linkClass}
              >
                Get Docker
              </a>
              .
            </p>
          </AlertDescription>
        </Alert>
      )}
    </StepFrame>
  )
}

export function NeedsStep({ teamId, intake, onNext, onBack }: StepProps) {
  const client = useQueryClient()
  const saved = intake.answers.needs ?? ''
  const [value, setValue] = useState(saved)
  const [error, setError] = useState<string | undefined>()
  const { pending, problem, run } = useStepSave(onNext)
  return (
    <StepFrame
      pending={pending}
      problem={problem}
      onBack={onBack}
      onSubmit={() => {
        const clean = value.trim()
        if (clean.length > NEEDS_MAX) {
          setError(
            `Use ${String(NEEDS_MAX)} characters or fewer. You have ${String(clean.length)}.`,
          )
          return
        }
        setError(undefined)
        const patch: IntakePatch = { needs: clean || null }
        void run(clean === saved.trim() ? null : () => saveIntake(client, teamId, patch))
      }}
    >
      <FormField
        label="Is there anything we should know to support you?"
        description="For example access needs, food needs, or help you’d like on the night. You can leave this empty."
        error={error}
      >
        <Textarea
          rows={5}
          value={value}
          maxLength={NEEDS_MAX * 2}
          onChange={(e) => {
            setValue(e.target.value)
          }}
        />
      </FormField>
      <p className="flex items-start gap-2 text-sm text-muted-foreground">
        <LockIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
        Only you, your team leader and the event managers can see this answer.
      </p>
    </StepFrame>
  )
}

export function ProjectStep({ teamId, onNext, onBack }: StepProps) {
  const client = useQueryClient()
  const project = useProject(teamId)
  if (project.isPending) {
    return (
      <p role="status" className="text-muted-foreground">
        Loading your project summary…
      </p>
    )
  }
  if (project.isError) {
    return (
      <Alert variant="destructive" role="alert">
        <AlertTitle>{errorMessage(project.error)}</AlertTitle>
      </Alert>
    )
  }
  return (
    <ProjectForm
      key={project.data.updated_at ?? 'new'}
      saved={project.data.summary ?? ''}
      onSave={(summary) => saveProject(client, teamId, summary)}
      onNext={onNext}
      onBack={onBack}
    />
  )
}

function ProjectForm({
  saved,
  onSave,
  onNext,
  onBack,
}: {
  saved: string
  onSave: (summary: string) => Promise<unknown>
  onNext: () => void
  onBack?: () => void
}) {
  const [value, setValue] = useState(saved)
  const [error, setError] = useState<string | undefined>()
  const { pending, problem, run } = useStepSave(onNext)
  return (
    <StepFrame
      pending={pending}
      problem={problem}
      onBack={onBack}
      onSubmit={() => {
        const clean = value.trim()
        if (clean.length > SUMMARY_MAX) {
          setError(`Use ${String(SUMMARY_MAX)} characters or fewer. A few sentences is plenty.`)
          return
        }
        setError(undefined)
        void run(clean === saved.trim() ? null : () => onSave(clean))
      }}
    >
      <FormField
        label="What does your team plan to build?"
        description="A few sentences: who it’s for, and what it will help them do. It’s fine if the idea changes. Your team and the event managers will see it."
        error={error}
      >
        <Textarea
          rows={6}
          value={value}
          maxLength={SUMMARY_MAX * 2}
          placeholder="For example: an app where our church’s youth group can share prayer requests and mark them as prayed for."
          onChange={(e) => {
            setValue(e.target.value)
          }}
        />
      </FormField>
    </StepFrame>
  )
}
