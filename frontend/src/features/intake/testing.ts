/** Test fixtures for the intake feature. Not used by the app. */
import type {
  Answers,
  DeviceOption,
  Devices,
  GitHubAccount,
  MemberIntake,
  MyIntake,
  Project,
} from './api'

export const MAC: DeviceOption = {
  id: 'macos-13-plus',
  label: 'Mac with macOS 13 (Ventura) or newer',
  hint: 'To check: open the Apple menu, then About This Mac.',
  family: 'macos',
  support: 'supported',
  message: null,
}

export const CHROMEBOOK: DeviceOption = {
  id: 'chromebook',
  label: 'Chromebook',
  hint: null,
  family: 'chromeos',
  support: 'unsupported',
  message:
    'Creator doesn’t run on Chromebooks. You can pair with a teammate, ask an organiser about a loan laptop, or join as a participant instead.',
}

export const NOT_SURE: DeviceOption = {
  id: 'not-sure',
  label: 'I’m not sure',
  hint: null,
  family: 'unknown',
  support: 'unknown',
  message: 'That’s fine. Ask someone to help you check which system your laptop runs.',
}

export const DEVICES: Devices = { options: [MAC, CHROMEBOOK, NOT_SURE] }

/** A GitHub account GitHub confirmed. */
export const DANIEL_GITHUB: GitHubAccount = {
  username: 'Daniel-Pcdemo-X9',
  user_id: 4242,
  avatar_url: 'data:image/gif;base64,R0lGODlhAQABAAAAACw=',
  verified: true,
  state: 'verified',
  checked_at: '2030-03-01T12:00:00Z',
}

/** The GitHub usernames the fake GitHub in these tests knows (any case). */
export const KNOWN_GITHUB_USERS = ['daniel-pcdemo-x9', 'maya-builds']

export function makeAnswers(overrides: Partial<Answers> = {}): Answers {
  return {
    skill_level: null,
    roles: [],
    device: null,
    github: null,
    needs: null,
    needs_hidden: false,
    updated_at: null,
    ...overrides,
  }
}

/** Recompute status and missing answers the way the API does. */
export function makeIntake(
  overrides: Partial<Omit<MyIntake, 'answers'>> & { answers?: Partial<Answers> } = {},
): MyIntake {
  const { answers: answerOverrides, ...rest } = overrides
  const answers = makeAnswers(answerOverrides)
  const isBuilder = rest.is_builder ?? true
  const missing = [
    ...(answers.skill_level ? [] : ['skill_level']),
    ...(answers.roles.length ? [] : ['roles']),
    ...(isBuilder && !answers.device ? ['device_os'] : []),
    ...(isBuilder && !answers.github ? ['github_username'] : []),
  ]
  const answered = Boolean(
    answers.skill_level ||
    answers.roles.length ||
    answers.device ||
    answers.github ||
    answers.needs,
  )
  return {
    team_id: 'team-1',
    team_name: 'Lamplight',
    event_name: 'Build Night Beirut',
    event_starts_at: '2030-03-10T16:00:00Z',
    event_timezone: 'Asia/Beirut',
    is_builder: isBuilder,
    is_leader: false,
    viewer: 'member',
    editable: true,
    closed_because: null,
    status: missing.length === 0 ? 'complete' : answered ? 'in_progress' : 'not_started',
    missing,
    attention: answers.github && !answers.github.verified ? ['github_username'] : [],
    answers,
    ...rest,
  }
}

/** Apply a PATCH body to an intake, as the API would. */
export function applyPatch(intake: MyIntake, patch: Record<string, unknown>): MyIntake {
  const answers: Partial<Answers> = { ...intake.answers }
  if ('skill_level' in patch) answers.skill_level = patch.skill_level as Answers['skill_level']
  if ('roles' in patch) answers.roles = (patch.roles ?? []) as Answers['roles']
  if ('device_os' in patch) {
    answers.device = DEVICES.options.find((o) => o.id === patch.device_os) ?? null
  }
  if ('needs' in patch) answers.needs = (patch.needs as string | null) ?? null
  if ('github_username' in patch) {
    const typed = ((patch.github_username as string | null) ?? '').trim().replace(/^@/, '')
    answers.github = typed
      ? { ...DANIEL_GITHUB, username: typed, user_id: KNOWN_GITHUB_USERS.indexOf(typed) + 1 }
      : null
  }
  return makeIntake({
    team_id: intake.team_id,
    team_name: intake.team_name,
    event_name: intake.event_name,
    event_starts_at: intake.event_starts_at,
    event_timezone: intake.event_timezone,
    is_builder: intake.is_builder,
    is_leader: intake.is_leader,
    viewer: intake.viewer,
    editable: intake.editable,
    closed_because: intake.closed_because,
    answers,
  })
}

export function makeProject(overrides: Partial<Project> = {}): Project {
  return {
    team_id: 'team-1',
    summary: null,
    updated_at: null,
    can_edit: false,
    ...overrides,
  }
}

export function makeMemberIntake(overrides: Partial<MemberIntake> = {}): MemberIntake {
  return {
    user_id: 'user-1',
    display_name: 'Maya Cohen',
    role: 'member',
    is_builder: false,
    status: 'not_started',
    missing: ['skill_level', 'roles'],
    attention: [],
    answers: makeAnswers(),
    ...overrides,
  }
}
