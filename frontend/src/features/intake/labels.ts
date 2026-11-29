import type { IntakeRole, IntakeStatus, SkillLevel } from './api'

/** INT-01 skill levels, in plain words (voice guide §1.2). */
export const SKILL_LEVELS: { value: SkillLevel; label: string; hint: string }[] = [
  {
    value: 'never_built',
    label: 'I’ve never built an app or website',
    hint: 'Perfect. Creator explains each step as you go.',
  },
  {
    value: 'some_experience',
    label: 'I’ve built a little',
    hint: 'Maybe a website, a spreadsheet tool or a class project.',
  },
  {
    value: 'experienced',
    label: 'I build apps or websites often',
    hint: 'At work, at school or for fun.',
  },
]

/** INT-01 roles. Several may apply. */
export const ROLES: { value: IntakeRole; label: string; hint: string }[] = [
  { value: 'design', label: 'Design', hint: 'How the app looks and feels' },
  { value: 'front_end', label: 'Front end', hint: 'The screens people tap and read' },
  { value: 'back_end', label: 'Back end', hint: 'Saving data and the parts people don’t see' },
  { value: 'content', label: 'Content', hint: 'Words, pictures and the story' },
  { value: 'other', label: 'Something else', hint: 'Tell your team on the night' },
]

export function skillLabel(value: SkillLevel | null | undefined): string | null {
  return SKILL_LEVELS.find((s) => s.value === value)?.label ?? null
}

export function roleLabels(values: IntakeRole[]): string[] {
  return ROLES.filter((r) => values.includes(r.value)).map((r) => r.label)
}

export const STATUS_LABELS: Record<IntakeStatus, string> = {
  complete: 'Done',
  in_progress: 'Started',
  not_started: 'Not started',
}

export const STATUS_VARIANTS: Record<IntakeStatus, 'success' | 'info' | 'outline'> = {
  complete: 'success',
  in_progress: 'info',
  not_started: 'outline',
}

/** What each required answer is called, for "still needed" lists. */
export const MISSING_LABELS: Record<string, string> = {
  skill_level: 'your experience',
  roles: 'what you’d like to work on',
  device_os: 'your laptop',
  github_username: 'your GitHub username',
}
