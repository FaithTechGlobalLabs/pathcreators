import { expect, type Locator, type Page } from '@playwright/test'

import { eventManagerSession, signedOutSession } from './fixtures'

/**
 * The key flows of the accessibility audit (E11.S3, NFR-10): sign in, join a team, fill the
 * intake, use the team page, and the console overview. The API is answered here, with state,
 * so a test can walk a whole flow (sign in, then land on the team page; save every intake step,
 * then see the review). Used by a11y-flows, keyboard and screen-reader specs.
 */

export const ME = eventManagerSession.user.id
export const TEAM = 'team-1'
export const EVENT_ID = '11111111-1111-4111-8111-111111111111'
export const INVITE_TOKEN = 'tok_ABCDEFGHIJKLMNOPQRSTUVWX'
export const GOOD_CODE = '123456'
/** A GitHub username the mock says doesn't exist. */
export const UNKNOWN_GITHUB = 'nobody-here-404'

export type Role = 'leader' | 'builder' | 'participant'

export function sessionFor(role: Role | 'event-manager') {
  if (role === 'event-manager') return eventManagerSession
  return {
    ...eventManagerSession,
    user: {
      ...eventManagerSession.user,
      email: 'maya@example.org',
      display_name: 'Maya Cohen',
      roles: ['participant'],
    },
  }
}

const event = {
  id: EVENT_ID,
  name: 'Build Night Beirut',
  timezone: 'Asia/Beirut',
  starts_at: '2030-03-10T16:00:00Z',
  ends_at: '2030-03-10T22:00:00Z',
  max_team_size: 6,
}

function team(role: Role) {
  const leader = role === 'leader'
  return {
    id: TEAM,
    name: 'Lamplight',
    status: 'approved',
    event,
    leader_user_id: leader ? ME : 'u-lina',
    members: [
      {
        user_id: leader ? ME : 'u-lina',
        display_name: leader ? 'Maya Cohen' : 'Lina Haddad',
        initials: leader ? 'MC' : 'LH',
        role: 'leader',
        is_builder: leader,
        github_username: null,
        avatar_url: null,
        joined_at: '2030-01-02T10:00:00Z',
      },
      {
        user_id: leader ? 'u-daniel' : ME,
        display_name: leader ? 'Daniel Saad' : 'Maya Cohen',
        initials: leader ? 'DS' : 'MC',
        role: 'member',
        is_builder: role !== 'participant',
        github_username: null,
        avatar_url: null,
        joined_at: '2030-01-02T10:00:00Z',
      },
    ],
    my_user_id: ME,
    my_role: leader ? 'leader' : 'member',
    decided_at: '2030-01-05T10:00:00Z',
    permissions: { manage: leader, edit_own_flag: true, leave: !leader, changes_open: true },
    created_at: '2030-01-01T10:00:00Z',
    withdrawn_at: null,
  }
}

const devices = {
  options: [
    {
      id: 'macos-13-plus',
      label: 'Mac with macOS 13 (Ventura) or newer',
      hint: 'To check: open the Apple menu, then About This Mac.',
      family: 'macos',
      support: 'supported',
      message: null,
    },
    {
      id: 'windows-10-11',
      label: 'Windows 10 or 11 laptop',
      hint: 'To check: open Start, then Settings, System and About.',
      family: 'windows',
      support: 'supported',
      message: null,
    },
    {
      id: 'chromebook',
      label: 'Chromebook',
      hint: null,
      family: 'chromeos',
      support: 'unsupported',
      message:
        'Creator doesn’t run on Chromebooks. You can pair with a teammate, ask your event manager about a loan laptop, or join as a participant instead.',
    },
  ],
}

// A 1x1 picture, so the avatar renders without the network.
const AVATAR =
  'data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAxIDEiPjxyZWN0IHdpZHRoPSIxIiBoZWlnaHQ9IjEiIGZpbGw9IiM1YjZiN2EiLz48L3N2Zz4='

function problem(status: number, code: string, message: string, field?: string) {
  return { status, json: { detail: { code, message, ...(field ? { field } : {}) } } }
}

export interface FlowState {
  session: object
  /** What the intake PATCHes and the project PUT received, in order. */
  saved: unknown[]
  /** Make the next intake save fail with a server error (once). */
  failNextSave: boolean
  /** Make joining fail because the team is full. */
  joinFull: boolean
  /** Make asking for a sign-in email fail (sign-in is busy). */
  failSignIn: boolean
  /** Answer the team (the team page's first request) this much later, like a slow network. */
  teamDelayMs: number
}

/**
 * Answer every API call the key flows make. `role` is who the signed-in person is on the team;
 * `signedIn: false` starts signed out, and a correct code signs them in.
 */
export async function mockKeyFlows(
  page: Page,
  {
    role: who = 'builder',
    signedIn = true,
  }: { role?: Role | 'event-manager'; signedIn?: boolean } = {},
): Promise<FlowState> {
  // An event manager sees the console; on the team page they get the leader's view.
  const role: Role = who === 'event-manager' ? 'leader' : who
  const state: FlowState = {
    session: signedIn ? sessionFor(who) : signedOutSession,
    saved: [],
    failNextSave: false,
    joinFull: false,
    teamDelayMs: 0,
    failSignIn: false,
  }
  const builder = role !== 'participant'
  const answers: Record<string, unknown> = {
    skill_level: null,
    roles: [],
    device: null,
    github: null,
    needs: null,
    needs_hidden: false,
    updated_at: null,
  }
  let summary: string | null = null

  const myIntake = () => {
    const missing = [
      answers.skill_level ? null : 'skill_level',
      (answers.roles as string[]).length ? null : 'roles',
      builder && !answers.device ? 'device_os' : null,
      builder && !answers.github ? 'github_username' : null,
    ].filter((m): m is string => m !== null)
    const touched = answers.updated_at !== null
    return {
      team_id: TEAM,
      team_name: 'Lamplight',
      event_name: event.name,
      event_starts_at: event.starts_at,
      event_timezone: event.timezone,
      is_builder: builder,
      is_leader: role === 'leader',
      editable: true,
      closed_because: null,
      status: missing.length === 0 ? 'complete' : touched ? 'in_progress' : 'not_started',
      missing,
      attention: [],
      answers: { ...answers },
    }
  }

  // Anything not answered below gets a plain 404 rather than reaching a server.
  await page.route('**/api/**', (route) =>
    route.fulfill(problem(404, 'not_found', 'Not found in the accessibility mocks.')),
  )
  await page.route('**/api/health', (route) =>
    route.fulfill({ json: { status: 'healthy', version: '0', environment: 'e2e', database: {} } }),
  )
  await page.route('**/api/auth/session', (route) => route.fulfill({ json: state.session }))

  // Sign-in: any address gets a code; only GOOD_CODE signs in.
  await page.route('**/api/auth/sign-in', async (route) => {
    if (!state.failSignIn) {
      return route.fulfill({ status: 202, json: { status: 'check_email' } })
    }
    // Slowly, as a busy server would: long enough for the page to show it is working.
    await new Promise((done) => setTimeout(done, 300))
    return route.fulfill(problem(503, 'try_again_shortly', 'Sign-in is busy.'))
  })
  await page.route('**/api/auth/sign-in/code', (route) => {
    const body = route.request().postDataJSON() as { code: string }
    if (body.code !== GOOD_CODE) {
      return route.fulfill(problem(400, 'invalid_code', 'That code didn’t work.'))
    }
    state.session = sessionFor(who)
    return route.fulfill({
      json: { ...sessionFor(who), next: null, switched_from: null },
    })
  })

  // Join.
  await page.route('**/api/teams/invites/preview', (route) =>
    route.fulfill({
      json: {
        kind: 'email',
        team_name: 'Lamplight',
        team_status: 'approved',
        leader_name: 'Lina Haddad',
        event,
        members: 1,
        member_avatars: [{ initials: 'LH', is_leader: true }],
        full: false,
        sent_to: 'm***@example.org',
        expires_at: '2030-01-10T10:00:00Z',
      },
    }),
  )
  await page.route('**/api/teams/invites/accept', (route) =>
    state.joinFull
      ? route.fulfill(problem(409, 'team_full', 'This team is full right now.'))
      : route.fulfill({ json: { team_id: TEAM } }),
  )
  // Your team, as "Your teams" and the home page read it: before the event, intake not started.
  const next = {
    kind: 'start_intake',
    label: 'Start your intake',
    href: `/teams/${TEAM}/intake`,
  }
  const progress = {
    status: 'not_started',
    step: 1,
    steps: builder ? 4 : 2,
    next_field: 'skill_level',
    editable: true,
  }
  await page.route('**/api/teams/mine', (route) =>
    route.fulfill({
      json: [
        {
          id: TEAM,
          name: 'Lamplight',
          status: 'approved',
          event,
          event_phase: 'upcoming',
          my_role: role === 'leader' ? 'leader' : 'member',
          is_builder: builder,
          my_intake: progress,
          next_action: next,
        },
      ],
    }),
  )
  await page.route('**/api/me/home', (route) =>
    route.fulfill({
      json: {
        // The role under the name in the sidebar; the home page itself isn't a key page.
        role: who === 'event-manager' ? 'manager' : role,
        team: null,
        other_teams: 0,
        managed_events: null,
      },
    }),
  )

  // The team page and its sections.
  await page.route(`**/api/teams/${TEAM}`, async (route) => {
    if (state.teamDelayMs) await new Promise((done) => setTimeout(done, state.teamDelayMs))
    await route.fulfill({ json: team(role) })
  })
  await page.route(`**/api/teams/${TEAM}/invites`, (route) =>
    route.fulfill({ json: { invites: [], join_link: null } }),
  )
  await page.route(`**/api/team-readiness/teams/${TEAM}`, (route) =>
    route.fulfill({
      json: {
        team_id: TEAM,
        role: builder ? 'builder' : 'participant',
        is_leader: role === 'leader',
        environment: 'ready',
        items: [
          { key: 'intake', status: 'todo', reason: 'not_started' },
          { key: 'repository', status: 'waiting', reason: 'can_create' },
          { key: 'deploy', status: 'waiting', reason: 'no_repository' },
        ],
        next_step: 'intake',
        done: 0,
        total: 3,
      },
    }),
  )
  await page.route(`**/api/team-repository/teams/${TEAM}`, (route) =>
    route.fulfill({
      json: {
        team_id: TEAM,
        stage: 'can_create',
        environment_state: 'awaiting_repo',
        can_create: role === 'leader',
        suggested_name: 'build-night-lamplight',
        repository: null,
        error: null,
        missing_usernames: [],
        members: [],
        resends_per_day: 3,
      },
    }),
  )
  const deployments = {
    team_id: TEAM,
    state: 'never_deployed',
    app_url: 'https://lamplight.apps.pathcreators.test',
    live: null,
    latest: null,
    recent: [],
  }
  await page.route(`**/api/deployments/teams/${TEAM}`, (route) =>
    route.fulfill({ json: deployments }),
  )
  await page.route(`**/api/team-context/teams/${TEAM}`, (route) =>
    route.fulfill({
      json: {
        ...deployments,
        live_sha: null,
        build: null,
        build_pending: false,
        build_error: null,
        app_logs: { collected_at: null, pods: [], logs: [], error: null },
      },
    }),
  )
  await page.route(`**/api/ai-usage/teams/${TEAM}`, (route) =>
    route.fulfill({
      json: {
        team_id: TEAM,
        team_name: 'Lamplight',
        event_id: EVENT_ID,
        status: 'ok',
        percent_used: 12,
        limiting: 'budget',
        budget_percent_used: 12,
        used_usd: 4.8,
        budget_usd: 40,
        spend_cap_usd: 50,
        tokens_used: 12345,
        tokens_limit: 2000000,
        requests_used: 12,
        requests_limit: 2000,
        rate_per_minute: 120,
        max_concurrent: 24,
        last_used_at: null,
        message: 'Your team has used 12% of its AI budget.',
      },
    }),
  )
  await page.route(`**/api/event-close/teams/${TEAM}/window`, (route) =>
    route.fulfill({
      json: {
        team_id: TEAM,
        event_name: event.name,
        timezone: event.timezone,
        opens_at: '2030-03-14T16:00:00Z',
        closes_at: '2030-03-14T20:00:00Z',
        closed_early: false,
        state: 'open',
      },
    }),
  )
  await page.route(`**/api/team-boards/${TEAM}`, (route) =>
    route.fulfill({
      json: {
        team_id: TEAM,
        status: 'preparing',
        mode: 'board_per_team',
        message: 'We’re making your team’s Miro board. This takes a few seconds.',
        view_link: null,
        embed_url: null,
        problem: null,
        can_replace: false,
      },
    }),
  )
  await page.route(`**/api/help/teams/${TEAM}/mine`, (route) =>
    route.fulfill({
      json: { team_id: TEAM, can_ask: true, retry_after_seconds: null, requests: [] },
    }),
  )
  await page.route(
    (url) => url.pathname === `/api/help/teams/${TEAM}`,
    (route) =>
      route.fulfill({
        json: { team_id: TEAM, counts: { open: 0, in_progress: 0, resolved: 0 }, requests: [] },
      }),
  )
  await page.route(`**/api/help/teams/${TEAM}/count`, (route) =>
    route.fulfill({ json: { team_id: TEAM, open: 0, in_progress: 0, unresolved: 0 } }),
  )
  await page.route('**/api/creator/release', (route) =>
    route.fulfill({
      json: {
        available: true,
        version: '1.0.0',
        unix_command: 'curl -fsSL https://pathcreators.test/api/creator/install.sh | sh',
        windows_command: 'irm https://pathcreators.test/api/creator/install.ps1 | iex',
      },
    }),
  )

  // The intake, with state: every save is kept and changes what the next read returns.
  await page.route('**/api/intake/devices', (route) => route.fulfill({ json: devices }))
  await page.route(`**/api/intake/teams/${TEAM}/me`, async (route) => {
    if (route.request().method() !== 'PATCH') return route.fulfill({ json: myIntake() })
    const patch = route.request().postDataJSON() as Record<string, unknown>
    state.saved.push(patch)
    if (state.failNextSave) {
      state.failNextSave = false
      return route.fulfill(problem(503, 'try_again_shortly', 'Saving is busy right now.'))
    }
    if (patch.github_username === UNKNOWN_GITHUB) {
      return route.fulfill(
        problem(
          422,
          'github_username_not_found',
          'That GitHub username doesn’t exist. Check the spelling. You can find yours at github.com/settings/profile.',
          'github_username',
        ),
      )
    }
    if ('skill_level' in patch) answers.skill_level = patch.skill_level
    if ('roles' in patch) answers.roles = patch.roles
    if ('needs' in patch) answers.needs = patch.needs
    if ('device_os' in patch) {
      answers.device = devices.options.find((d) => d.id === patch.device_os) ?? null
    }
    if ('github_username' in patch) {
      const username = patch.github_username as string | null
      answers.github = username
        ? {
            username,
            user_id: 4242,
            avatar_url: AVATAR,
            verified: true,
            state: 'verified',
            checked_at: '2030-01-05T10:00:00Z',
          }
        : null
    }
    answers.updated_at = '2030-01-05T10:00:00Z'
    return route.fulfill({ json: myIntake() })
  })
  await page.route(`**/api/intake/teams/${TEAM}/project`, async (route) => {
    if (route.request().method() === 'PUT') {
      const body = route.request().postDataJSON() as { summary: string }
      state.saved.push(body)
      summary = body.summary || null
    }
    return route.fulfill({
      json: {
        team_id: TEAM,
        summary,
        updated_at: summary ? '2030-01-05T10:00:00Z' : null,
        can_edit: role === 'leader',
      },
    })
  })
  await page.route(`**/api/intake/teams/${TEAM}/members`, (route) =>
    route.fulfill(problem(404, 'not_found', 'Only the leader sees this.')),
  )

  // The console overview, for event managers.
  await page.route('**/api/events', (route) =>
    route.fulfill({
      json: [{ ...event, status: 'open', ends_at: '2030-03-10T23:00:00Z' }],
    }),
  )
  await page.route(`**/api/console-overview/events/${EVENT_ID}`, (route) =>
    route.fulfill({ json: consoleOverview() }),
  )
  // The console overview's other numbers: no help, no alerts, no activity yet.
  await page.route(`**/api/help/events/${EVENT_ID}*`, (route) =>
    route.fulfill({
      json: {
        event_id: EVENT_ID,
        counts: { open: 0, in_progress: 0, resolved: 0 },
        requests: [],
        managers: [],
      },
    }),
  )
  await page.route(`**/api/alerts/events/${EVENT_ID}`, (route) =>
    route.fulfill({
      json: { alerts: [], token_flags: [], webhook: { configured: false } },
    }),
  )
  await page.route('**/api/console-actions/audit*', (route) =>
    route.fulfill({ json: { entries: [], next_before: null } }),
  )
  return state
}

function overviewTeam(i: number) {
  const words = ['Lamplight', 'Beacon', 'Harbour', 'Cedar', 'Olive', 'Mustard']
  const flagged = i % 3 === 0
  return {
    team_id: `00000000-0000-4000-8000-${String(i).padStart(12, '0')}`,
    team_name: `${words[i % words.length] ?? 'Team'} ${String(i + 1).padStart(2, '0')}`,
    team_status: 'approved',
    stage: 'active',
    needs_attention: flagged,
    attention: flagged ? ['help_open'] : [],
    members: { total: 6, builders: 4, participants: 2 },
    intake: { complete: 5, total: 6 },
    usernames: { verified: 3, unverified: 1, missing: 0 },
    provisioning: {
      state: 'active',
      parts: [{ part: 'namespace', state: 'succeeded' }],
      last_error: null,
    },
    repo: { created: true, requested: true, url: 'https://github.com/faithtech/x', problem: false },
    invites: { invited: 4, accepted: 4, pending: 0, pending_over_24h: 0, failed: 0 },
    onboarding: { onboarded: 4, builders: 4 },
    ai: {
      status: 'ok',
      percent_used: 20 + i * 5,
      limiting: 'budget',
      used_usd: 10,
      budget_usd: 50,
      spend_cap_usd: 50,
    },
    design:
      i === 1
        ? {
            status: 'ok',
            percent_used: 30,
            limiting: 'requests',
            used_usd: 0,
            budget_usd: 0,
            spend_cap_usd: 50,
          }
        : null,
    last_deploy: {
      status: 'succeeded',
      started_at: '2030-03-10T16:37:00Z',
      finished_at: '2030-03-10T16:40:00Z',
      log_url: 'https://github.com/faithtech/x/actions/runs/1',
    },
    deployed_ok: true,
    help: { open: flagged ? 1 : 0, in_progress: 0, oldest_at: null },
    database: { state: 'ok', bytes: 40 * 1024 * 1024, limit_mb: 1024 },
  }
}

function consoleOverview() {
  const teams = Array.from({ length: 6 }, (_, i) => overviewTeam(i))
  return {
    event_id: EVENT_ID,
    event_name: event.name,
    event_timezone: event.timezone,
    window_opens_at: '2030-03-10T16:00:00Z',
    window_closes_at: '2030-03-10T22:00:00Z',
    window_open: true,
    generated_at: '2030-03-10T17:00:00Z',
    counts: {
      teams: teams.length,
      needs_attention: teams.filter((t) => t.needs_attention).length,
      by_stage: { active: teams.length },
    },
    teams: [...teams].sort((a, b) => Number(b.needs_attention) - Number(a.needs_attention)),
  }
}

/** The key pages, for the checks every page gets. */
export const KEY_PAGES: {
  name: string
  path: string
  role: Role | 'event-manager'
  signedIn: boolean
  heading: string | RegExp
}[] = [
  {
    name: 'sign-in',
    path: '/sign-in',
    role: 'builder',
    signedIn: false,
    heading: 'Sign in to PathCreators',
  },
  {
    name: 'join',
    path: `/join#token=${INVITE_TOKEN}`,
    role: 'builder',
    signedIn: true,
    heading: 'Join Lamplight',
  },
  {
    name: 'intake',
    path: `/teams/${TEAM}/intake`,
    role: 'leader',
    signedIn: true,
    heading: 'Your intake for Lamplight',
  },
  {
    name: 'team page',
    path: `/teams/${TEAM}`,
    role: 'leader',
    signedIn: true,
    heading: 'Lamplight',
  },
  {
    name: 'console overview',
    path: '/console',
    role: 'event-manager',
    signedIn: true,
    heading: 'Overview',
  },
  {
    name: 'console teams',
    path: '/console/teams',
    role: 'event-manager',
    signedIn: true,
    heading: 'Teams',
  },
]

/**
 * Start writing down what the route announcer says (every non-empty text, in order). The shell
 * stays across moves inside the app, so one call covers every page change until a reload.
 */
export async function recordAnnouncements(page: Page) {
  await page.evaluate(() => {
    const w = window as unknown as { said?: string[] }
    w.said = []
    const announcer = document.querySelector('[data-testid="route-announcer"]')
    if (!announcer) throw new Error('no route announcer')
    new MutationObserver(() => {
      const text = announcer.textContent
      if (text) w.said?.push(text)
    }).observe(announcer, { childList: true, characterData: true, subtree: true })
  })
}

/** What the route announcer has said since `recordAnnouncements`. */
export async function announcements(page: Page): Promise<string[]> {
  return page.evaluate(() => (window as unknown as { said?: string[] }).said ?? [])
}

/** Wait for the page's own content, not only the shell. */
export async function keyPageReady(page: Page, heading: string | RegExp) {
  await expect(page.getByRole('heading', { level: 1, name: heading })).toBeVisible()
  if (page.url().includes('/teams/') && !page.url().includes('/intake')) {
    // The team page: its tabs, and the open tab's first section.
    await expect(page.getByRole('tablist', { name: 'Team page' })).toBeVisible()
    await expect(
      page.getByRole('tabpanel').getByRole('heading', { level: 2 }).first(),
    ).toBeVisible()
  }
  if (page.url().endsWith('/console')) {
    await expect(page.getByRole('heading', { name: 'Needs attention', level: 2 })).toBeVisible()
    await expect(page.getByRole('link', { name: /Lamplight 01/ })).toBeVisible()
  }
  if (page.url().includes('/console/teams')) {
    // A table on wider screens, a list of cards on phones (C-02).
    await expect(
      page.getByRole('table', { name: 'Teams' }).or(page.getByRole('list', { name: 'Teams' })),
    ).toBeVisible()
  }
  if (page.url().includes('/intake')) {
    await expect(page.getByRole('heading', { level: 2 })).toBeVisible()
  }
}

export interface Stop {
  /** Stable per element for the page's life, to tell one stop from the next. */
  id: string
  tag: string
  name: string
  role: string | null
  /**
   * The best contrast between the focus indicator and what is behind it: an outline or ring
   * (box-shadow) that the element has only while focused, in a colour that isn't see-through.
   * 0 when focus adds nothing visible. WCAG 2.4.7, measured as 2.4.11 / 1.4.11 ask (3:1).
   */
  ringContrast: number
  /** What the indicator is, for messages. */
  ring: string
  /**
   * The stop is the calendar button inside a date-and-time field: the browser's own control,
   * whose ring is checked from the pixels instead (`expectVisibleFocus`).
   */
  picker: boolean
  inViewport: boolean
  /** A short description, for messages. */
  label: string
}

/** Describe the focused element: what a sighted keyboard user and a screen reader get. */
export async function focused(page: Page): Promise<Stop> {
  return page.evaluate(() => {
    const el = document.activeElement as HTMLElement | null
    if (!el || el === document.body) {
      return {
        id: 'body',
        tag: 'body',
        name: '',
        role: null,
        ringContrast: 0,
        ring: 'nothing focused',
        picker: false,
        inViewport: false,
        label: '<body>',
      }
    }
    const w = window as unknown as { e2eStops?: number }
    if (!el.dataset.e2eStop) {
      w.e2eStops = (w.e2eStops ?? 0) + 1
      el.dataset.e2eStop = String(w.e2eStops)
    }

    // Colours as the browser resolves them (oklab, color(), transparency), through a canvas.
    const ctx = document.createElement('canvas').getContext('2d', { willReadFrequently: true })
    if (!ctx) throw new Error('no canvas')
    const rgba = (colour: string): [number, number, number, number] => {
      ctx.reset()
      ctx.fillStyle = '#000'
      ctx.fillStyle = colour
      ctx.fillRect(0, 0, 1, 1)
      const [r = 0, g = 0, b = 0, a = 0] = ctx.getImageData(0, 0, 1, 1).data
      return [r, g, b, a / 255]
    }
    const luminance = ([r, g, b]: number[]) => {
      const [lr = 0, lg = 0, lb = 0] = [r, g, b].map((v = 0) => {
        const c = v / 255
        return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
      })
      return 0.2126 * lr + 0.7152 * lg + 0.0722 * lb
    }
    const contrast = (a: number[], b: number[]) => {
      const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x)
      return ((hi ?? 0) + 0.05) / ((lo ?? 0) + 0.05)
    }
    // What the ring is drawn over: the nearest solid background around the element.
    let backdrop: number[] = [255, 255, 255]
    for (let node = el.parentElement; node; node = node.parentElement) {
      const [r, g, b, a] = rgba(getComputedStyle(node).backgroundColor)
      if (a > 0.99) {
        backdrop = [r, g, b]
        break
      }
    }
    const over = ([r, g, b, a]: number[]) =>
      [r, g, b].map((v = 0, i) => v * (a ?? 1) + (backdrop[i] ?? 0) * (1 - (a ?? 1)))
    // Split a box-shadow list at its top-level commas: "rgb(1, 2, 3) 0px 0px 0px 2px, ...".
    const shadows = (value: string) =>
      value === 'none'
        ? []
        : value.split(/,(?![^(]*\))/).map((part) => {
            const colour = /^\s*([a-z-]+\([^)]*\)|#[0-9a-f]+|[a-z]+)/i.exec(part.trim())?.[1] ?? ''
            const lengths = (part.replace(colour, '').match(/-?[\d.]+px/g) ?? []).map(parseFloat)
            return { part: part.trim(), colour, blur: lengths[2] ?? 0, spread: lengths[3] ?? 0 }
          })

    // The same element, not focused: a hidden copy beside it for a moment, with the same
    // attributes (so the same CSS applies) but no name, so it can't take a radio group's
    // choice. Whatever the element has only while focused is the ring.
    const copy = el.cloneNode(false) as HTMLElement
    copy.removeAttribute('name')
    copy.style.position = 'absolute'
    copy.style.visibility = 'hidden'
    el.after(copy)
    const rest = getComputedStyle(copy)
    const restShadows = shadows(rest.boxShadow).map((s) => s.part)
    const restOutline = `${rest.outlineStyle} ${rest.outlineWidth} ${rest.outlineColor}`
    copy.remove()

    const now = getComputedStyle(el)
    const candidates: { what: string; contrast: number }[] = []
    for (const s of shadows(now.boxShadow)) {
      if (restShadows.includes(s.part) || (s.spread < 1 && s.blur < 1)) continue
      const colour = rgba(s.colour)
      if (colour[3] === 0) continue
      candidates.push({ what: `ring ${s.part}`, contrast: contrast(over(colour), backdrop) })
    }
    const outline = `${now.outlineStyle} ${now.outlineWidth} ${now.outlineColor}`
    if (
      now.outlineStyle !== 'none' &&
      parseFloat(now.outlineWidth) >= 1 &&
      outline !== restOutline
    ) {
      const colour = rgba(now.outlineColor)
      if (colour[3] > 0) {
        candidates.push({ what: `outline ${outline}`, contrast: contrast(over(colour), backdrop) })
      }
    }
    const best = candidates.sort((a, b) => b.contrast - a.contrast)[0]

    const rect = el.getBoundingClientRect()
    const labelled = el.getAttribute('aria-labelledby')
    const name = (
      el.getAttribute('aria-label') ??
      (labelled
        ? labelled
            .split(' ')
            .map((id) => document.getElementById(id)?.textContent ?? '')
            .join(' ')
        : null) ??
      (el as HTMLInputElement).labels?.[0]?.textContent ??
      el.textContent
    )
      .replace(/\s+/g, ' ')
      .trim()
    const role = el.getAttribute('role')
    const tag = el.tagName.toLowerCase()
    return {
      id: el.dataset.e2eStop,
      tag,
      name,
      role,
      ringContrast: best?.contrast ?? 0,
      ring: best ? `${best.what} (${best.contrast.toFixed(2)}:1)` : 'no ring when focused',
      // The calendar button inside a date-and-time field has focus while the field itself no
      // longer matches :focus.
      picker:
        el instanceof HTMLInputElement &&
        /^(date|datetime-local|time|month|week)$/.test(el.type) &&
        !el.matches(':focus'),
      inViewport:
        rect.width > 0 &&
        rect.height > 0 &&
        rect.bottom > 0 &&
        rect.right > 0 &&
        rect.top < window.innerHeight &&
        rect.left < window.innerWidth,
      label: `<${tag}${role ? ` role=${role}` : ''}> ${name}`.slice(0, 120),
    }
  })
}

/**
 * The focused stop shows a focus indicator with at least 3:1 contrast. For a date field's
 * calendar button (drawn by the browser, out of reach of computed styles) compare the pixels:
 * the field with the button focused against the field once focus has moved on (one Tab), then
 * Shift+Tab returns to the button.
 */
export async function expectVisibleFocus(page: Page, stop: Stop) {
  if (!stop.picker) {
    expect(stop.ringContrast, `focus on ${stop.label}: ${stop.ring}`).toBeGreaterThanOrEqual(3)
    return
  }
  const field = page.locator(`[data-e2e-stop="${stop.id}"]`)
  const box = await field.boundingBox()
  if (!box) throw new Error(`calendar button off screen: ${stop.label}`)
  // Inside the field's border, so the field's own ring (drawn outside it) doesn't count.
  const clip = { x: box.x + 2, y: box.y + 2, width: box.width - 4, height: box.height - 4 }
  const focusedShot = await page.screenshot({ clip, animations: 'disabled' })
  await page.keyboard.press('Tab')
  const restShot = await page.screenshot({ clip, animations: 'disabled' })
  await page.keyboard.press('Shift+Tab')
  expect((await focused(page)).picker, 'Shift+Tab went back to the calendar button').toBe(true)
  const changed = await page.evaluate(
    async ([a, b]) => {
      const pixels = async (base64: string) => {
        const blob = await (await fetch(`data:image/png;base64,${base64}`)).blob()
        const image = await createImageBitmap(blob)
        const canvas = new OffscreenCanvas(image.width, image.height)
        const ctx = canvas.getContext('2d')
        if (!ctx) throw new Error('no canvas')
        ctx.drawImage(image, 0, 0)
        return ctx.getImageData(0, 0, image.width, image.height).data
      }
      const luminance = (r: number, g: number, b: number) => {
        const [lr = 0, lg = 0, lb = 0] = [r, g, b].map((v) => {
          const c = v / 255
          return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
        })
        return 0.2126 * lr + 0.7152 * lg + 0.0722 * lb
      }
      const [on, off] = await Promise.all([pixels(a), pixels(b)])
      // Pixels that the focus changed, with at least 3:1 against what was there before.
      let count = 0
      for (let i = 0; i < on.length; i += 4) {
        const x = luminance(on[i] ?? 0, on[i + 1] ?? 0, on[i + 2] ?? 0)
        const y = luminance(off[i] ?? 0, off[i + 1] ?? 0, off[i + 2] ?? 0)
        if ((Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05) >= 3) count++
      }
      return count
    },
    [focusedShot.toString('base64'), restShot.toString('base64')] as const,
  )
  // A ring around a 16px button changes well over 40 device pixels.
  expect(changed, `calendar button in ${stop.label}: no visible ring`).toBeGreaterThan(40)
}

/**
 * Press Tab (or Shift+Tab) until `target` has focus, checking every stop on the way shows a
 * visible focus indicator inside the viewport. Returns the stops, for order checks. Fails if
 * the target isn't reached within `max` presses (a trap, or a control you can't reach).
 */
export async function tabTo(
  page: Page,
  target: Locator,
  { max = 60, backwards = false }: { max?: number; backwards?: boolean } = {},
): Promise<Stop[]> {
  const stops: Stop[] = []
  for (let i = 0; i < max; i++) {
    await page.keyboard.press(backwards ? 'Shift+Tab' : 'Tab')
    const stop = await focused(page)
    stops.push(stop)
    expect(stop.tag, `Tab stop ${String(i + 1)} lost focus`).not.toBe('body')
    await expectVisibleFocus(page, stop)
    expect(stop.inViewport, `focused but off screen: ${stop.label}`).toBe(true)
    if (await target.evaluate((el) => el === document.activeElement)) return stops
  }
  throw new Error(
    `Tab never reached the target in ${String(max)} presses. Stops: ${stops.map((s) => s.label).join(' | ')}`,
  )
}

/** The accessible names of the error messages a control is described by. */
export async function describedBy(control: Locator): Promise<string> {
  return control.evaluate((el) =>
    (el.getAttribute('aria-describedby') ?? '')
      .split(' ')
      .filter(Boolean)
      .map((id) => document.getElementById(id)?.textContent ?? '')
      .join(' '),
  )
}

/** Wait until animations (dialog fade-in) settle, so axe sees final colours. */
export async function settle(page: Page) {
  await page.mouse.move(0, 0)
  await page.waitForFunction(() =>
    document.getAnimations().every((animation) => animation.playState !== 'running'),
  )
}
