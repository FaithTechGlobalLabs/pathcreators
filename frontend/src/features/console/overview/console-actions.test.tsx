import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { callTo, signedIn, stubApi, type Reply } from '../../../app/auth/testing'
import { axe } from '../../../test/axe'
import { Console } from '../Console'
import type { EventOverview, TeamOverview } from './_team-overview-api'
import { panel } from './team-overview'

/**
 * E12.S2.T1: the per-team action bar on the console overview and in a team's "Manage" view.
 * Every action asks first (with a reason where the API takes one), shows its status at once,
 * calls the owning story's API and refetches.
 */

afterEach(() => {
  vi.unstubAllGlobals()
})

const EVENT = '11111111-1111-4111-8111-111111111111'
const PENDING = '00000000-0000-4000-8000-000000000001'
const ACTIVE = '00000000-0000-4000-8000-000000000002'
const FAILED = '00000000-0000-4000-8000-000000000003'
const MAYA = '22222222-2222-4222-8222-222222222222'
const LINA = '33333333-3333-4333-8333-333333333333'

function event() {
  return {
    id: EVENT,
    name: 'Build Night Beirut',
    status: 'open',
    timezone: 'Asia/Beirut',
    starts_at: '2030-03-10T16:00:00Z',
    ends_at: '2030-03-10T23:00:00Z',
    window_opens_at: '2030-03-10T16:00:00Z',
    window_closes_at: '2030-03-10T22:00:00Z',
    window_closed_early_at: null,
    window_latest_close: '2030-03-11T23:00:00Z',
  }
}

function team(id: string, name: string, overrides: Partial<TeamOverview> = {}): TeamOverview {
  return {
    team_id: id,
    team_name: name,
    team_status: 'approved',
    stage: 'active',
    needs_attention: false,
    attention: [],
    members: { total: 2, builders: 2, participants: 0 },
    intake: { complete: 2, total: 2 },
    usernames: { verified: 2, unverified: 0, missing: 0 },
    provisioning: { state: 'active', parts: [], last_error: null },
    repo: { created: true, requested: true, url: 'https://github.com/x/y', problem: false },
    invites: { invited: 2, accepted: 1, pending: 1, pending_over_24h: 0, failed: 0 },
    onboarding: { onboarded: 2, builders: 2 },
    ai: {
      status: 'ok',
      percent_used: 40,
      limiting: 'budget',
      used_usd: 12,
      budget_usd: 30,
      spend_cap_usd: 50,
    },
    design: null,
    last_deploy: null,
    deployed_ok: false,
    help: { open: 0, in_progress: 0, oldest_at: null },
    database: null,
    ...overrides,
  }
}

function overview(teams: TeamOverview[]): EventOverview {
  return {
    event_id: EVENT,
    event_name: 'Build Night Beirut',
    event_timezone: 'Asia/Beirut',
    window_opens_at: '2030-03-10T16:00:00Z',
    window_closes_at: '2030-03-10T22:00:00Z',
    window_open: true,
    generated_at: '2030-03-10T17:00:00Z',
    counts: {
      teams: teams.length,
      needs_attention: teams.filter((t) => t.needs_attention).length,
      by_stage: {
        awaiting_approval: teams.filter((t) => t.stage === 'awaiting_approval').length,
        rejected: 0,
        setting_up: 0,
        failed: teams.filter((t) => t.stage === 'failed').length,
        awaiting_repo: 0,
        ready: 0,
        active: teams.filter((t) => t.stage === 'active').length,
        closed: 0,
        removing: 0,
      },
    },
    teams,
  }
}

const TEAMS = [
  team(PENDING, 'Compass', {
    team_status: 'pending',
    stage: 'awaiting_approval',
    needs_attention: true,
    attention: ['awaiting_approval'],
    ai: { ...team('', '').ai, status: 'not_set_up' },
  }),
  team(FAILED, 'Ember', {
    stage: 'failed',
    needs_attention: true,
    attention: ['provisioning_failed'],
  }),
  team(ACTIVE, 'Lamplight'),
]

const access = {
  event_id: EVENT,
  off_team: [],
  teams: [
    {
      team_id: ACTIVE,
      name: 'Lamplight',
      status: 'approved',
      suspension: null,
      members: [
        { user_id: LINA, display_name: 'Lina', role: 'leader', is_builder: true, suspension: null },
        { user_id: MAYA, display_name: 'Maya', role: 'member', is_builder: true, suspension: null },
      ],
    },
  ],
}

const repository = {
  team_id: ACTIVE,
  stage: 'ready',
  environment_state: 'active',
  can_create: false,
  suggested_name: 'bnb-lamplight',
  repository: { name: 'bnb-lamplight', full_name: 'org/bnb-lamplight', url: 'https://x' },
  error: null,
  missing_usernames: [],
  resends_per_day: 3,
  members: [
    {
      user_id: LINA,
      display_name: 'Lina',
      is_leader: true,
      is_builder: true,
      github_login: 'lina',
      status: 'accepted',
      invited_at: null,
      accepted_at: null,
      accepted_login: 'lina',
      error: null,
      can_resend: false,
    },
    {
      user_id: MAYA,
      display_name: 'Maya',
      is_leader: false,
      is_builder: true,
      github_login: 'maya',
      status: 'pending',
      invited_at: null,
      accepted_at: null,
      accepted_login: null,
      error: null,
      can_resend: true,
    },
  ],
}

const quota = {
  team_id: ACTIVE,
  team_name: 'Lamplight',
  event_id: EVENT,
  set_up: true,
  source: 'event_defaults',
  budget_usd: 30,
  spend_cap_usd: 50,
  max_budget_usd: 41.03,
  token_limit: 1000,
  request_limit: 100,
  rate_per_minute: 60,
  burst: 10,
  max_concurrent: 4,
  used_usd: 12,
  used_tokens: 400,
  used_requests: 20,
}

const environments = {
  event_id: EVENT,
  provisioning_enabled: true,
  approved_without_environment: [],
  environments: [],
}

const audit = { entries: [], next_before: null }
const overviewPath = `/api/console-overview/events/${EVENT}`

function renderConsole(
  routes: Record<string, (init?: RequestInit, url?: string) => Reply | Promise<Reply>> = {},
) {
  const mock = stubApi(signedIn({ roles: ['event-manager'] }), {
    'GET /api/events': () => ({ body: [event()] }),
    [`GET ${overviewPath}`]: () => ({ body: overview(TEAMS) }),
    [`GET /api/events/${EVENT}/access`]: () => ({ body: access }),
    [`GET /api/team-environments/events/${EVENT}`]: () => ({ body: environments }),
    [`GET /api/team-repository/teams/${ACTIVE}`]: () => ({ body: repository }),
    [`GET /api/console-actions/teams/${ACTIVE}/quota`]: () => ({ body: quota }),
    'GET /api/console-actions/audit': () => ({ body: audit }),
    ...routes,
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <MemoryRouter>
      <QueryClientProvider client={client}>
        <Console panels={[panel]} />
      </QueryClientProvider>
    </MemoryRouter>,
  )
  return { mock, ...view }
}

async function row(name: string) {
  const table = await screen.findByRole('table', { name: 'Readiness and usage' })
  return within(table).getByRole('row', { name: new RegExp(name) })
}

function deferred() {
  let resolve: (reply: Reply) => void = () => undefined
  const promise = new Promise<Reply>((r) => {
    resolve = r
  })
  return { promise, resolve }
}

describe('the per-team action bar', () => {
  it('approves from the row: asks first, shows the status at once, then refetches', async () => {
    const user = userEvent.setup()
    const answer = deferred()
    const { mock } = renderConsole({
      [`POST /api/teams/${PENDING}/approve`]: () => answer.promise,
    })
    const compass = await row('Compass')
    await user.click(within(compass).getByRole('button', { name: 'Approve Compass' }))
    const dialog = screen.getByRole('dialog', { name: 'Approve Compass?' })
    expect((await axe(dialog)).violations).toEqual([])
    await user.type(
      within(dialog).getByRole('textbox', { name: /Note for the team leader/ }),
      'Welcome',
    )
    const before = callTo(mock, overviewPath).count
    await user.click(within(dialog).getByRole('button', { name: 'Approve team' }))

    // Optimistic: the row already says what is happening and where it is heading.
    expect(await within(await row('Compass')).findByText('Approving Compass…')).toBeVisible()
    expect(within(await row('Compass')).getAllByText('Setting up').length).toBeGreaterThan(0)
    expect(callTo(mock, `/api/teams/${PENDING}/approve`).body).toEqual({ reason: 'Welcome' })

    answer.resolve({ body: {} })
    expect(
      await within(await row('Compass')).findByText(
        'Compass is approved. Its space is being set up.',
      ),
    ).toBeVisible()
    await waitFor(() => {
      expect(callTo(mock, overviewPath).count).toBeGreaterThan(before)
    })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('keeps a refused confirmation open, explains it, and returns focus to the button', async () => {
    const user = userEvent.setup()
    const answer = deferred()
    renderConsole({ [`POST /api/teams/${PENDING}/approve`]: () => answer.promise })
    await user.click(within(await row('Compass')).getByRole('button', { name: 'Approve Compass' }))
    const dialog = screen.getByRole('dialog', { name: 'Approve Compass?' })
    await user.click(within(dialog).getByRole('button', { name: 'Approve team' }))

    // While the request runs the row has already moved on (its Approve button is gone), yet
    // the dialog stays mounted, busy, and can't be dismissed.
    expect(await within(dialog).findByRole('button', { name: 'Approving…' })).toBeDisabled()
    await user.keyboard('{Escape}')
    expect(dialog).toBeInTheDocument()
    expect(
      within(dialog).queryByRole('button', { name: 'Approve Compass' }),
    ).not.toBeInTheDocument()
    expect(screen.queryAllByRole('button', { name: 'Approve Compass', hidden: true })).toHaveLength(
      0,
    )

    answer.resolve({
      status: 409,
      body: { detail: { code: 'event_full', message: 'This event is full. Make room first.' } },
    })
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      'This event is full. Make room first.',
    )
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    })
    // The row is back as it was, and focus is on its (re-rendered) Approve button.
    const approve = within(await row('Compass')).getByRole('button', { name: 'Approve Compass' })
    await waitFor(() => {
      expect(approve).toHaveFocus()
    })
  })

  it('needs a reason to reject, and keeps the dialog open when the API refuses', async () => {
    const user = userEvent.setup()
    const { mock } = renderConsole({
      [`POST /api/teams/${PENDING}/reject`]: () => ({
        status: 409,
        body: { detail: { code: 'event_ended', message: 'This event has ended.' } },
      }),
    })
    await user.click(within(await row('Compass')).getByRole('button', { name: 'Reject Compass' }))
    const dialog = screen.getByRole('dialog', { name: 'Reject Compass?' })
    await user.click(within(dialog).getByRole('button', { name: 'Reject team' }))
    expect(within(dialog).getByText(/Give a reason/)).toBeVisible()
    expect(callTo(mock, `/api/teams/${PENDING}/reject`).count).toBe(0)

    await user.type(within(dialog).getByRole('textbox', { name: /Reason/ }), 'No project idea yet.')
    await user.click(within(dialog).getByRole('button', { name: 'Reject team' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('This event has ended.')
    expect(callTo(mock, `/api/teams/${PENDING}/reject`).body).toEqual({
      reason: 'No project idea yet.',
    })
    // The row is put back as it was.
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(
      within(await row('Compass')).getAllByText('Waiting for approval').length,
    ).toBeGreaterThan(0)
  })

  it('retries a failed setup from the row', async () => {
    const user = userEvent.setup()
    const { mock } = renderConsole({
      [`POST /api/team-environments/teams/${FAILED}/retry`]: () => ({ body: {} }),
    })
    await user.click(
      within(await row('Ember')).getByRole('button', { name: 'Retry setup for Ember' }),
    )
    await user.click(screen.getByRole('button', { name: 'Retry setup' }))
    expect(await screen.findByText('Setup for Ember is being tried again.')).toBeVisible()
    expect(callTo(mock, `/api/team-environments/teams/${FAILED}/retry`).count).toBe(1)
  })

  it('closes AI access early and keeps it open longer, for the whole event', async () => {
    const user = userEvent.setup()
    const { mock } = renderConsole({
      [`POST /api/events/${EVENT}/window/close`]: () => ({ body: event() }),
    })
    await row('Compass')
    expect(screen.getByText(/AI access is open until/)).toBeVisible()
    expect(screen.getByRole('button', { name: 'Keep AI access open longer' })).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Close AI access now' }))
    const dialog = screen.getByRole('dialog', { name: /Close AI access for Build Night Beirut/ })
    await user.type(within(dialog).getByRole('textbox', { name: /Reason/ }), 'Venue closing')
    await user.click(within(dialog).getByRole('button', { name: 'Close AI access' }))
    expect(await screen.findByText(/AI access is closed\./)).toBeVisible()
    expect(callTo(mock, `/api/events/${EVENT}/window/close`).body).toEqual({
      reason: 'Venue closing',
    })
  })
})

describe("a team's Manage view", () => {
  async function openManage(user: ReturnType<typeof userEvent.setup>) {
    await user.click(
      within(await row('Lamplight')).getByRole('button', { name: 'Manage Lamplight' }),
    )
    const dialog = await screen.findByRole('dialog', { name: 'Lamplight' })
    await within(dialog).findByRole('table', { name: 'Members of Lamplight' })
    return dialog
  }

  it('lists every action and member, with no axe violations', async () => {
    const user = userEvent.setup()
    renderConsole()
    const dialog = await openManage(user)
    for (const name of ['Pause AI access for Lamplight', 'Change AI quota for Lamplight']) {
      expect(within(dialog).getByRole('button', { name })).toBeVisible()
    }
    const members = within(dialog).getByRole('table', { name: 'Members of Lamplight' })
    const maya = within(members).getByRole('row', { name: /Maya/ })
    expect(within(maya).getByText('Invited, waiting')).toBeVisible()
    expect(within(maya).getByRole('button', { name: 'Resend invite to Maya' })).toBeVisible()
    expect(within(maya).getByRole('button', { name: 'Pause AI access for Maya' })).toBeVisible()
    expect(await within(dialog).findByText('Nothing has happened to Lamplight yet.')).toBeVisible()
    expect((await axe(dialog)).violations).toEqual([])
  })

  it('pauses one builder with a reason, shown at once', async () => {
    const user = userEvent.setup()
    const { mock } = renderConsole({
      [`POST /api/events/${EVENT}/teams/${ACTIVE}/members/${MAYA}/suspend`]: () => ({
        body: { changed: true, access },
      }),
    })
    const dialog = await openManage(user)
    await user.click(within(dialog).getByRole('button', { name: 'Pause AI access for Maya' }))
    const confirm = screen.getByRole('dialog', { name: 'Pause AI access for Maya?' })
    expect(within(confirm).getByText(/never kept in the audit log/)).toBeVisible()
    await user.type(within(confirm).getByRole('textbox', { name: /Reason/ }), 'Sharing her token')
    await user.click(within(confirm).getByRole('button', { name: 'Pause AI access' }))
    expect(await within(dialog).findByText('AI access is paused for Maya.')).toBeVisible()
    expect(
      callTo(mock, `/api/events/${EVENT}/teams/${ACTIVE}/members/${MAYA}/suspend`).body,
    ).toEqual({ reason: 'Sharing her token' })
  })

  it('lifts the AI quota, sending only what changed', async () => {
    const user = userEvent.setup()
    const { mock } = renderConsole({
      [`PUT /api/console-actions/teams/${ACTIVE}/quota`]: () => ({
        body: {
          changed: true,
          quota: { ...quota, budget_usd: 40, source: 'manual' },
          warnings: ['The request limit is at or below what the team has already sent (20).'],
        },
      }),
    })
    const dialog = await openManage(user)
    await user.click(within(dialog).getByRole('button', { name: 'Change AI quota for Lamplight' }))
    const form = screen.getByRole('dialog', { name: "Change Lamplight's AI quota" })
    const budget = await within(form).findByRole('spinbutton', { name: /AI budget/ })
    expect(within(form).getByText(/The budget can be at most \$41\.03/)).toBeVisible()
    expect(
      within(form).getByText(/Saving stops this quota following the event’s defaults/),
    ).toBeVisible()

    await user.click(within(form).getByRole('button', { name: 'Save quota' }))
    expect(within(form).getByRole('alert')).toHaveTextContent('Change at least one value first.')

    // E13.S3: never above the spend cap minus the team's fixed costs.
    await user.clear(budget)
    await user.type(budget, '45')
    await user.click(within(form).getByRole('button', { name: 'Save quota' }))
    expect(within(form).getByText(/most AI budget Lamplight can have is \$41\.03/)).toBeVisible()
    await user.clear(budget)
    await user.type(budget, '40')
    const tokens = within(form).getByRole('spinbutton', { name: /Token limit/ })
    // Below what the team has used: allowed, with a warning that its AI pauses.
    await user.clear(tokens)
    await user.type(tokens, '300')
    expect(
      within(form).getByText(/token limit is at or below what the team has already used \(400\)/),
    ).toBeVisible()
    await user.clear(tokens)
    await user.type(tokens, '-3')
    await user.click(within(form).getByRole('button', { name: 'Save quota' }))
    expect(within(form).getByText("Token limit can't be negative.")).toBeVisible()
    await user.clear(tokens)
    await user.type(tokens, '1000')
    await user.type(within(form).getByRole('textbox', { name: /Reason/ }), 'Demo needs room')
    await user.click(within(form).getByRole('button', { name: 'Save quota' }))
    expect(
      await within(dialog).findByText(
        "Lamplight's AI quota is saved. The request limit is at or below what the team has already sent (20).",
      ),
    ).toBeVisible()
    const put = mock.mock.calls.find(([, init]) => init?.method === 'PUT')
    const sent = put?.[1]?.body
    expect(JSON.parse(typeof sent === 'string' ? sent : '{}')).toEqual({
      budget_usd: '40',
      reason: 'Demo needs room',
    })
  })

  it("resends an invite and creates the repository on the team's behalf", async () => {
    const user = userEvent.setup()
    const { mock } = renderConsole({
      [`GET /api/team-repository/teams/${ACTIVE}`]: () => ({
        body: { ...repository, stage: 'can_create', repository: null },
      }),
      [`POST /api/team-repository/teams/${ACTIVE}/members/${MAYA}/resend`]: () => ({
        body: repository,
      }),
      [`POST /api/console-actions/teams/${ACTIVE}/repository`]: () => ({ body: repository }),
    })
    const dialog = await openManage(user)
    await user.click(within(dialog).getByRole('button', { name: 'Resend invite to Maya' }))
    await user.click(screen.getByRole('button', { name: 'Resend invite' }))
    expect(await within(dialog).findByText('Maya has a new GitHub invitation.')).toBeVisible()

    await user.click(
      within(dialog).getByRole('button', { name: 'Create repository for Lamplight' }),
    )
    const form = screen.getByRole('dialog', { name: "Create Lamplight's repository for them?" })
    expect(within(form).getByText(/on the team's behalf/)).toBeVisible()
    const name = within(form).getByRole('textbox', { name: /Repository name/ })
    await waitFor(() => {
      expect(name).toHaveValue('bnb-lamplight')
    })
    await user.click(within(form).getByRole('button', { name: 'Create repository' }))
    expect(
      await within(dialog).findByText("Lamplight's repository is being created."),
    ).toBeVisible()
    expect(callTo(mock, `/api/console-actions/teams/${ACTIVE}/repository`).body).toEqual({
      name: 'bnb-lamplight',
    })
  })
})
