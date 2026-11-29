import type { MyIntake } from './api'

/**
 * The wizard's steps, in order. Each step saves its own answers when you continue
 * (save-as-you-go), so a member can stop after any step and pick up where they left off.
 *
 * To add a step: add its id here and to `STEPS` with the required field it fills, then add its
 * component to `STEP_COMPONENTS` in `IntakeWizard.tsx`.
 */
export type StepId = 'skill' | 'roles' | 'device' | 'github' | 'needs' | 'project' | 'review'

export interface StepDef {
  id: StepId
  title: string
  /** The answer this step fills, by the API's field name (`MyIntake.missing`). */
  field?: string
  /** Show this step to this member? Omit for everyone. */
  applies?: (intake: MyIntake) => boolean
}

export const STEPS: StepDef[] = [
  { id: 'skill', title: 'Your experience', field: 'skill_level' },
  { id: 'roles', title: 'What you’d like to do', field: 'roles' },
  { id: 'device', title: 'Your laptop', field: 'device_os' },
  { id: 'github', title: 'Your GitHub username', field: 'github_username' },
  { id: 'needs', title: 'Anything we should know' },
  { id: 'project', title: 'Your team’s project', applies: (intake) => intake.is_leader },
  { id: 'review', title: 'Check your answers' },
]

export function stepsFor(intake: MyIntake): StepDef[] {
  return STEPS.filter((step) => step.applies?.(intake) ?? true)
}

export function isStepId(value: string | null, steps: StepDef[]): value is StepId {
  return steps.some((step) => step.id === value)
}

/**
 * Where to start when someone opens the wizard: the first step with a required answer still
 * missing, or the review once everything required is in.
 */
export function resumeStep(intake: MyIntake, steps: StepDef[]): StepId {
  if (!intake.editable) return 'review'
  const open = steps.find((step) => step.field && intake.missing.includes(step.field))
  if (open) return open.id
  return intake.status === 'not_started' ? (steps[0]?.id ?? 'review') : 'review'
}
