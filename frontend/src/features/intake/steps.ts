import type { StepState } from '../../components/ui/stepper'
import type { MyIntake } from './api'

/**
 * The wizard's steps, in order: five for everyone (audit E-08 merged the two short first steps
 * and put the leader's project summary with the last questions). Each step saves its own answers
 * when you continue (save-as-you-go), so a member can stop after any step and pick up where they
 * left off. The step is in the address (`?step=about`).
 *
 * To add a step: add its id here and to `STEPS` with the required fields it fills, then add its
 * component to `STEP_COMPONENTS` in `IntakeWizard.tsx`.
 */
export type StepId = 'about' | 'device' | 'github' | 'needs' | 'review'

export interface StepDef {
  id: StepId
  /** Short, for the stepper. */
  label: string
  /** The step's heading. */
  title: string
  /** The required answers this step fills, by the API's field names (`MyIntake.missing`). */
  fields: string[]
}

/** Old step names, so links in emails and bookmarks still land on the right step. */
const LEGACY: Record<string, StepId> = {
  skill: 'about',
  roles: 'about',
  project: 'needs',
}

export function stepsFor(intake: MyIntake): StepDef[] {
  return [
    { id: 'about', label: 'About you', title: 'About you', fields: ['skill_level', 'roles'] },
    { id: 'device', label: 'Laptop', title: 'Your laptop', fields: ['device_os'] },
    { id: 'github', label: 'GitHub', title: 'Your GitHub username', fields: ['github_username'] },
    intake.is_leader
      ? {
          id: 'needs',
          label: 'Project',
          title: 'Your team’s project',
          fields: [],
        }
      : { id: 'needs', label: 'Anything else', title: 'Anything we should know', fields: [] },
    { id: 'review', label: 'Review', title: 'Check your answers', fields: [] },
  ]
}

/** The step named in the address, old names included; null if it isn't one. */
export function stepFromParam(value: string | null, steps: StepDef[]): StepId | null {
  if (value === null) return null
  const id = LEGACY[value] ?? value
  return steps.some((step) => step.id === id) ? (id as StepId) : null
}

/**
 * Where to start when someone opens the wizard: the first step with a required answer still
 * missing, or the review once everything required is in.
 */
export function resumeStep(intake: MyIntake, steps: StepDef[]): StepId {
  if (!intake.editable) return 'review'
  const open = steps.find((step) => step.fields.some((f) => intake.missing.includes(f)))
  if (open) return open.id
  return intake.status === 'not_started' ? (steps[0]?.id ?? 'review') : 'review'
}

/** Is everything this step asks for answered? Steps with only optional answers: once passed. */
function answered(intake: MyIntake, step: StepDef, passed: boolean): boolean {
  if (step.fields.length === 0) return passed || intake.status === 'complete'
  return step.fields.every((f) => !intake.missing.includes(f))
}

/**
 * Each step's state for the stepper. A step is done only when its answers are in, so the
 * progress never looks finished while something is missing (audit E-06); a step left behind
 * with a missing answer needs attention.
 */
export function stepStates(intake: MyIntake, steps: StepDef[], current: number): StepState[] {
  return steps.map((step, i) => {
    if (i === current) return 'current'
    // The review is reachable (and done) once every answer is in.
    if (step.id === 'review')
      return current >= steps.length || intake.status === 'complete' ? 'complete' : 'upcoming'
    if (answered(intake, step, i < current)) return 'complete'
    return i < current ? 'attention' : 'upcoming'
  })
}

/** About a minute a step, for what is still to do: "about 3 min" (audit E-06). */
export function minutesLeft(states: StepState[], steps: StepDef[]): number {
  return steps.filter((step, i) => step.id !== 'review' && states[i] !== 'complete').length
}
