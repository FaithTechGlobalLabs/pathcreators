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

/** Is everything this step REQUIRES of this person in (`missing` holds only what is required)? */
function requiredIn(intake: MyIntake, step: StepDef): boolean {
  return step.fields.every((f) => !intake.missing.includes(f))
}

/** Has this person actually given this step's answer (required for them or not)? */
function given(intake: MyIntake, step: StepDef): boolean {
  const { answers } = intake
  switch (step.id) {
    case 'about':
      return answers.skill_level !== null && answers.roles.length > 0
    case 'device':
      return answers.device !== null
    case 'github':
      return answers.github !== null
    default:
      // "Anything else" / the project and the review have no answer to point at.
      return false
  }
}

/**
 * Each step's state for the stepper (#13, #30), from the answers and where you are only, so it
 * reads the same before and after a reload. A step behind you is done when what it requires of
 * you is in, and needs attention when it isn't (audit E-06). A step ahead of you is done only
 * when you have really answered it: a participant's laptop and GitHub steps (not required of
 * them), "Anything else" and the review never look done ahead of you. The review is done once
 * you've finished. (Going back from the review keeps it reachable: `reachableUpTo`.)
 */
export function stepStates(intake: MyIntake, steps: StepDef[], current: number): StepState[] {
  return steps.map((step, i) => {
    if (i === current) return 'current'
    if (step.id === 'review') return current >= steps.length ? 'complete' : 'upcoming'
    if (i < current) return requiredIn(intake, step) ? 'complete' : 'attention'
    return given(intake, step) && requiredIn(intake, step) ? 'complete' : 'upcoming'
  })
}

/**
 * How far the stepper lets you jump ahead: the furthest step you've been to in this visit, or
 * the review once everything required is in (it was reachable before the reload too).
 */
export function reachableUpTo(intake: MyIntake, steps: StepDef[], furthest: number): number {
  return intake.missing.length === 0 ? steps.length - 1 : furthest
}

/** About a minute a step, for what is still to do: "about 3 min" (audit E-06). */
export function minutesLeft(states: StepState[], steps: StepDef[]): number {
  return steps.filter((step, i) => step.id !== 'review' && states[i] !== 'complete').length
}
