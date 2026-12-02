import { useQueryClient } from '@tanstack/react-query'
import { ArrowLeftIcon, ArrowRightIcon, LockIcon } from 'lucide-react'
import { useState, type ReactNode, type SyntheticEvent } from 'react'

import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { FormField } from '../../components/ui/form-field'
import { Skeleton } from '../../components/ui/skeleton'
import { StickyActionBar } from '../../components/ui/sticky-action-bar'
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
import { CheckboxChoices, CompactRadioList, RadioChoices } from './ChoiceList'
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

/** The form around a step: its fields, a problem if saving failed, and Back / Continue. */
export function StepFrame({
  onSubmit,
  onBack,
  pending,
  problem,
  submitLabel = 'Continue',
  message = 'Saved when you continue',
  children,
}: {
  onSubmit: () => void
  onBack?: () => void
  pending: boolean
  problem: string | null
  submitLabel?: string
  /** A short note on the left of the bar (wide screens). */
  message?: ReactNode
  children: ReactNode
}) {
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault()
    onSubmit()
  }
  return (
    <form className="grid gap-8" noValidate onSubmit={submit}>
      {children}
      {problem && (
        <Alert variant="destructive" role="alert">
          <AlertTitle>We couldn’t save this step.</AlertTitle>
          <AlertDescription>
            <p>{problem}</p>
          </AlertDescription>
        </Alert>
      )}
      {/* A bar that stays in reach on phones (audit E-10). Back, then Continue: in the order Tab
          takes them (F-05). While saving, the buttons are busy rather than disabled, so focus
          stays on the one pressed and comes back to it with the reason if the save fails (F-06). */}
      <StickyActionBar width="narrow" message={message} className="mt-0">
        {onBack && (
          <Button
            type="button"
            variant="outline"
            onClick={onBack}
            busy={pending}
            className="max-sm:h-11"
          >
            <ArrowLeftIcon aria-hidden="true" />
            Back
          </Button>
        )}
        <Button type="submit" busy={pending} className="max-sm:h-11">
          {pending ? 'Saving…' : submitLabel}
          {!pending && <ArrowRightIcon aria-hidden="true" />}
        </Button>
      </StickyActionBar>
    </form>
  )
}

function sameList(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((v) => b.includes(v))
}

/** Experience and roles, one step (audit E-08), saved together. */
export function AboutStep({ teamId, intake, onNext, onBack }: StepProps) {
  const client = useQueryClient()
  const savedSkill = intake.answers.skill_level ?? null
  const savedRoles = intake.answers.roles
  const [skill, setSkill] = useState<SkillLevel | null>(savedSkill)
  const [roles, setRoles] = useState<IntakeRole[]>(savedRoles)
  const [skillError, setSkillError] = useState<string | undefined>()
  const [rolesError, setRolesError] = useState<string | undefined>()
  const { pending, problem, run } = useStepSave(onNext)
  return (
    <StepFrame
      pending={pending}
      problem={problem}
      onBack={onBack}
      onSubmit={() => {
        const noSkill = !skill
        const noRoles = roles.length === 0
        setSkillError(
          noSkill ? 'Pick the one that fits you best. There’s no wrong answer.' : undefined,
        )
        setRolesError(
          noRoles ? 'Pick at least one. You can try something new on the night.' : undefined,
        )
        if (noSkill || noRoles) {
          // Put focus on the first question that needs an answer.
          const first = document.querySelector<HTMLInputElement>(
            noSkill ? 'input[name="skill_level"]' : '[data-roles] button[role="checkbox"]',
          )
          first?.focus()
          return
        }
        const patch: IntakePatch = {}
        if (skill !== savedSkill) patch.skill_level = skill
        if (!sameList(roles, savedRoles)) patch.roles = roles
        void run(Object.keys(patch).length === 0 ? null : () => saveIntake(client, teamId, patch))
      }}
    >
      <RadioChoices
        name="skill_level"
        legend="How much have you built before?"
        description="This helps your team share the work, and helps Creator explain things at the right level."
        choices={SKILL_LEVELS}
        value={skill}
        error={skillError}
        onChange={(v) => {
          setSkill(v)
          setSkillError(undefined)
        }}
      />
      <div data-roles>
        <CheckboxChoices
          legend="What would you like to work on?"
          description="Pick as many as you like. It helps your team leader share out the work."
          choices={ROLES}
          value={roles}
          error={rolesError}
          onChange={(v) => {
            setRoles(v)
            setRolesError(undefined)
          }}
        />
      </div>
    </StepFrame>
  )
}

const SUPPORT_GROUPS = {
  supported: 'Works with Creator',
  unknown: 'Might not work',
  unsupported: 'Won’t run Creator',
} as const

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
      <div className="grid gap-2" aria-busy="true">
        <p role="status" className="sr-only">
          Loading the list of laptops…
        </p>
        <Skeleton className="h-5 w-56" />
        <Skeleton className="h-44 rounded-lg" />
        <Skeleton className="h-24 rounded-lg" />
      </div>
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
      submitLabel={!builder && !value ? 'Skip this step' : 'Continue'}
      onSubmit={() => {
        if (builder && !value) {
          setError('Pick the laptop you’ll bring, or “I’m not sure”.')
          return
        }
        setError(undefined)
        void run(value === saved ? null : () => saveIntake(client, teamId, { device_os: value }))
      }}
    >
      <CompactRadioList
        name="device_os"
        legend="Which laptop will you bring?"
        description={
          builder
            ? 'Creator, your AI pair-builder, runs on your own laptop. Tell us which one you’ll bring, so we can help before the event if it won’t work.'
            : 'You’re joining as a participant, so you don’t need a laptop that runs Creator. If you’ll bring one, tell us which. You can skip this step.'
        }
        optional={!builder}
        choices={[...options]
          .sort((a, b) => SUPPORT_ORDER[a.support] - SUPPORT_ORDER[b.support])
          .map((o) => ({
            value: o.id,
            label: o.label,
            hint: o.hint,
            group: SUPPORT_GROUPS[o.support],
          }))}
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
        <div
          data-testid="docker-note"
          className="grid gap-1 rounded-lg border bg-subtle px-4 py-3 text-sm"
        >
          <p className="font-medium">Before the event: install Docker</p>
          <div className="text-muted-foreground">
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
          </div>
        </div>
      )}
    </StepFrame>
  )
}

const SUPPORT_ORDER = { supported: 0, unknown: 1, unsupported: 2 } as const

/**
 * The last questions: anything we should know (optional), and for the leader the team's project
 * summary (INT-03). Each is saved only if it changed.
 */
export function NeedsStep({ teamId, intake, onNext, onBack }: StepProps) {
  const project = useProject(teamId, intake.is_leader)
  if (intake.is_leader && project.isPending) {
    return (
      <div className="grid gap-3" aria-busy="true">
        <p role="status" className="sr-only">
          Loading your project summary…
        </p>
        <Skeleton className="h-5 w-64" />
        <Skeleton className="h-36 rounded-lg" />
      </div>
    )
  }
  if (intake.is_leader && project.isError) {
    return (
      <Alert variant="destructive" role="alert">
        <AlertTitle>{errorMessage(project.error)}</AlertTitle>
      </Alert>
    )
  }
  return (
    <NeedsForm
      teamId={teamId}
      intake={intake}
      savedSummary={intake.is_leader ? (project.data?.summary ?? '') : null}
      onNext={onNext}
      onBack={onBack}
    />
  )
}

function NeedsForm({
  teamId,
  intake,
  savedSummary,
  onNext,
  onBack,
}: StepProps & { savedSummary: string | null }) {
  const client = useQueryClient()
  const savedNeeds = intake.answers.needs ?? ''
  const [needs, setNeeds] = useState(savedNeeds)
  const [summary, setSummary] = useState(savedSummary ?? '')
  const [needsError, setNeedsError] = useState<string | undefined>()
  const [summaryError, setSummaryError] = useState<string | undefined>()
  const { pending, problem, run } = useStepSave(onNext)
  return (
    <StepFrame
      pending={pending}
      problem={problem}
      onBack={onBack}
      onSubmit={() => {
        const cleanNeeds = needs.trim()
        const cleanSummary = summary.trim()
        const tooLongSummary = savedSummary !== null && cleanSummary.length > SUMMARY_MAX
        const tooLongNeeds = cleanNeeds.length > NEEDS_MAX
        setSummaryError(
          tooLongSummary
            ? `Use ${String(SUMMARY_MAX)} characters or fewer. A few sentences is plenty.`
            : undefined,
        )
        setNeedsError(
          tooLongNeeds
            ? `Use ${String(NEEDS_MAX)} characters or fewer. You have ${String(cleanNeeds.length)}.`
            : undefined,
        )
        if (tooLongSummary || tooLongNeeds) return
        const summaryChanged = savedSummary !== null && cleanSummary !== savedSummary.trim()
        const needsChanged = cleanNeeds !== savedNeeds.trim()
        if (!summaryChanged && !needsChanged) {
          void run(null)
          return
        }
        void run(async () => {
          if (summaryChanged) await saveProject(client, teamId, cleanSummary)
          if (needsChanged) await saveIntake(client, teamId, { needs: cleanNeeds || null })
        })
      }}
    >
      {savedSummary !== null && (
        <FormField
          label="What does your team plan to build?"
          description="A few sentences: who it’s for, and what it will help them do. It’s fine if the idea changes. Your team and the event managers will see it."
          error={summaryError}
        >
          <Textarea
            rows={5}
            value={summary}
            maxLength={SUMMARY_MAX * 2}
            placeholder="For example: an app where our church’s youth group can share prayer requests and mark them as prayed for."
            onChange={(e) => {
              setSummary(e.target.value)
            }}
          />
        </FormField>
      )}
      <div className="grid gap-2">
        <FormField
          label={
            <>
              Is there anything we should know to support you?{' '}
              <span className="font-normal text-muted-foreground">(optional)</span>
            </>
          }
          description="For example access needs, food needs, or help you’d like on the night."
          error={needsError}
        >
          <Textarea
            rows={4}
            value={needs}
            maxLength={NEEDS_MAX * 2}
            onChange={(e) => {
              setNeeds(e.target.value)
            }}
          />
        </FormField>
        <p className="flex items-start gap-2 text-sm text-muted-foreground">
          <LockIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          Only you, your team leader and the event managers can see this answer.
        </p>
      </div>
    </StepFrame>
  )
}
