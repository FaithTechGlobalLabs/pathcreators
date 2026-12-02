import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, expectTypeOf, it, vi } from 'vitest'

import type { paths } from '../../api/client'
import { applyRouteGuards } from '../../app/auth/guards'
import { callTo, CSRF, signedIn, stubApi, type Reply } from '../../app/auth/testing'
import type { SessionState } from '../../app/auth/session'
import { axePage } from '../../test/axe'
import type { EventItem, EventTeam, EventTeams } from './api'
import { nav } from './nav'
import { routes } from './routes'
import { TestToaster } from './testing'

afterEach(() => {
  vi.unstubAllGlobals()
})

const manager = signedIn({
  roles: ['participant'],
  event_roles: [{ event_id: 'ev-1', role: 'event-manager' }],
})

/** A build night's fixed costs per team, set-up to teardown (E13.S3): inside the $50 cap. */
const okSpend: EventItem['spend'] = {
  window_hours: 5.5,
  hosting_hours: 413.5,
  database_hours: 797.5,
  fixed_per_team: {
    hosting_usd: 4.5996,
    database_usd: 3.4179,
    ci_usd: 0.96,
    design_usd: 0,
    total_usd: 8.9775,
  },
  ai_budget_per_team_usd: 41.0225,
  min_ai_budget_usd: 1,
  minimum_cap_usd: 10,
  within_cap: true,
  prices_frozen: false,
  estimate: true,
}

function makeEvent(overrides: Partial<EventItem> = {}): EventItem {
  return {
    id: 'ev-1',
    name: 'Build Night Beirut',
    slug: 'build-night-beirut',
    timezone: 'Asia/Beirut',
    starts_at: '2030-03-10T16:00:00Z',
    ends_at: '2030-03-10T22:00:00Z',
    build_starts_at: '2030-03-10T16:30:00Z',
    window_opens_at: '2030-03-10T16:00:00Z',
    window_closes_at: '2030-03-10T21:30:00Z',
    window_closed_early_at: null,
    window_latest_close: '2030-03-11T22:00:00Z',
    max_teams: 10,
    max_team_size: 6,
    default_quotas: { ai_tokens: 2_000_000, ai_requests: 2_000, design_requests: 200 },
    spend_cap_usd: 50,
    auto_approve_teams: false,
    miro_mode: 'board_per_team',
    miro_frame_mode_allowed: false,
    status: 'upcoming',
    locked_fields: [],
    capacity: {
      status: 'ok',
      source: 'settings',
      peak_factor: 2,
      overlapping_events: 0,
      checks: [],
    },
    spend: okSpend,
    counts: {
      teams: { pending: 0, approved: 0, rejected: 0, withdrawn: 0 },
      members: 0,
      builders: 0,
      attention: {
        pending_approvals: 0,
        open_help_requests: 0,
        unassigned_help_requests: 0,
        total: 0,
      },
    },
    created_at: '2030-01-01T00:00:00Z',
    updated_at: '2030-01-01T00:00:00Z',
    ...overrides,
  }
}

function makeTeam(overrides: Partial<EventTeam> = {}): EventTeam {
  return {
    id: 'team-1',
    name: 'Lamplight',
    status: 'pending',
    leader_name: 'Lina Haddad',
    members: 3,
    builders: 1,
    created_at: '2030-01-02T10:00:00Z',
    decided_at: null,
    decided_by_name: null,
    auto_approved: false,
    decision_reason: null,
    withdrawn_at: null,
    ...overrides,
  }
}

function makeTeams(teams: EventTeam[], overrides: Partial<EventTeams> = {}): EventTeams {
  return {
    event_id: 'ev-1',
    max_teams: 10,
    approved: teams.filter((t) => t.status === 'approved').length,
    pending: teams.filter((t) => t.status === 'pending').length,
    auto_approve_teams: false,
    decisions_open: true,
    teams,
    ...overrides,
  }
}

const APPROVED = makeTeam({
  id: 'team-2',
  name: 'Beacon',
  status: 'approved',
  leader_name: 'Omar Khalil',
  members: 1,
  builders: 0,
  decided_at: '2030-01-03T10:00:00Z',
  decided_by_name: 'Sam Manager',
})
const REJECTED = makeTeam({
  id: 'team-3',
  name: 'Harbor',
  status: 'rejected',
  decided_at: '2030-01-03T11:00:00Z',
  decided_by_name: 'Sam Manager',
  decision_reason: 'Your project summary is empty.',
})
const WITHDRAWN = makeTeam({
  id: 'team-4',
  name: 'Gone',
  status: 'withdrawn',
  withdrawn_at: '2030-01-04T10:00:00Z',
})

function renderAt(path: string, session: SessionState, api: Record<string, () => Reply> = {}) {
  const mock = stubApi(session, api)
  const router = createMemoryRouter(
    [...applyRouteGuards(routes, [nav]), { index: true, element: <h1>Home page</h1> }],
    { initialEntries: [path] },
  )
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <main>
        <RouterProvider router={router} />
      </main>
      <TestToaster />
    </QueryClientProvider>,
  )
  return { mock, router, ...view }
}

/** The team's row (a table row on wide screens, a card on phones). */
async function row(teamId: string) {
  const marker = await screen.findByTestId(`team-row-${teamId}`)
  const container = marker.closest('tr') ?? marker
  return within(container)
}

describe('API contract', () => {
  it('the approval paths are in the OpenAPI document', () => {
    expectTypeOf<paths>().toHaveProperty('/api/teams/events/{event_id}')
    expectTypeOf<paths>().toHaveProperty('/api/teams/{team_id}/approve')
    expectTypeOf<paths>().toHaveProperty('/api/teams/{team_id}/reject')
  })
})

describe("the event's teams", () => {
  it('shows the event’s own counts in the stats and on the Teams tab', async () => {
    const counts = {
      teams: { pending: 2, approved: 5, rejected: 1, withdrawn: 0 },
      members: 23,
      builders: 9,
      attention: {
        pending_approvals: 2,
        open_help_requests: 1,
        unassigned_help_requests: 1,
        total: 3,
      },
    }
    renderAt('/events/ev-1', manager, {
      'GET /api/events/ev-1': () => ({ body: makeEvent({ counts }) }),
      'GET /api/teams/events/ev-1': () => ({ body: makeTeams([makeTeam()]) }),
    })
    const stats = within(await screen.findByTestId('event-stats'))
    expect(stats.getByText('5')).toBeVisible()
    expect(stats.getByText('2')).toBeVisible()
    expect(stats.getByText('23')).toBeVisible()
    expect(stats.getByText('9 building with Claude Code')).toBeVisible()
    expect(stats.getByRole('button', { name: 'Review teams' })).toBeVisible()
    expect(screen.getByRole('tab', { name: /Teams/ })).toHaveTextContent('Teams2 waiting')
  })

  it('lists teams with their status, waiting ones first, with no axe violations', async () => {
    const { container } = renderAt('/events/ev-1', manager, {
      'GET /api/events/ev-1': () => ({ body: makeEvent() }),
      'GET /api/teams/events/ev-1': () => ({
        body: makeTeams([makeTeam(), APPROVED, REJECTED, WITHDRAWN]),
      }),
    })
    const pending = await row('team-1')
    expect(within(screen.getByTestId('event-stats')).getByText('of 10 places')).toBeVisible()
    expect(screen.getByText(/You approve each team/)).toBeVisible()
    // Waiting teams come first, under their own heading.
    const headings = screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)
    expect(headings.slice(0, 3)).toEqual([
      'Waiting for approval1',
      'Approved1',
      'Not approved or withdrawn2',
    ])
    expect(pending.getByRole('rowheader')).toHaveTextContent('Lamplight')
    expect(pending.getByText(/3 people/)).toHaveTextContent('3 people · 1 builder')
    expect(pending.getByRole('button', { name: 'Approve Lamplight' })).toBeVisible()
    expect(pending.getByRole('button', { name: 'Reject Lamplight' })).toBeVisible()

    const approved = await row('team-2')
    expect(approved.getByText('Approved')).toBeVisible()
    expect(approved.getByText(/1 person/)).toHaveTextContent('1 person · 0 builders')
    expect(approved.getByText(/Approved by Sam Manager, Thu, 3 Jan 2030, 12:00/)).toBeVisible()
    expect(approved.queryByRole('button', { name: /^Approve/ })).toBeNull()
    // Rejecting an approved team is in its "…" menu, out of the way.
    await userEvent.click(approved.getByRole('button', { name: 'More for Beacon' }))
    expect(await screen.findByRole('menuitem', { name: 'Reject team' })).toBeVisible()
    await userEvent.keyboard('{Escape}')

    const rejected = await row('team-3')
    expect(rejected.getByText('Not approved')).toBeVisible()
    expect(rejected.getByText('Your project summary is empty.')).toBeVisible()
    expect(rejected.getByRole('button', { name: 'Approve Harbor' })).toBeVisible()
    expect(rejected.queryByRole('button', { name: /^Reject/ })).toBeNull()

    const withdrawn = await row('team-4')
    expect(withdrawn.getByText('Withdrawn')).toBeVisible()
    expect(withdrawn.queryByRole('button', { name: /Approve|Reject|More/ })).toBeNull()

    expect(await axePage(container)).toHaveNoViolations()
  })

  it('approves a team with an optional note and says the leader was emailed', async () => {
    let decided = false
    const { mock, container } = renderAt('/events/ev-1', manager, {
      'GET /api/events/ev-1': () => ({ body: makeEvent() }),
      'GET /api/teams/events/ev-1': () => ({
        body: makeTeams([
          decided
            ? makeTeam({
                status: 'approved',
                decided_at: '2030-01-05T10:00:00Z',
                decided_by_name: 'Maya',
              })
            : makeTeam(),
        ]),
      }),
      'POST /api/teams/team-1/approve': () => {
        decided = true
        return { body: makeTeam({ status: 'approved' }) }
      },
    })
    await userEvent.click(await screen.findByRole('button', { name: 'Approve Lamplight' }))
    const dialog = await screen.findByRole('dialog', { name: 'Approve Lamplight?' })
    expect(within(dialog).getByLabelText(/^Note for the team leader/)).toHaveAccessibleDescription(
      'Optional. It goes in the approval email.',
    )
    expect(await axePage(container.ownerDocument.body)).toHaveNoViolations()
    await userEvent.type(within(dialog).getByRole('textbox'), '  Welcome aboard!  ')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Approve team' }))

    expect(
      await screen.findByText("Lamplight is approved. We've emailed the team leader."),
    ).toBeVisible()
    expect(screen.queryByRole('dialog')).toBeNull()
    const call = callTo(mock, '/api/teams/team-1/approve')
    expect(call.body).toEqual({ reason: 'Welcome aboard!' })
    expect(call.headers.get('X-CSRF-Token')).toBe(CSRF)
    expect(await (await row('team-1')).findByText('Approved')).toBeVisible()
  })

  it('an approval without a note sends no reason', async () => {
    const { mock } = renderAt('/events/ev-1', manager, {
      'GET /api/events/ev-1': () => ({ body: makeEvent() }),
      'GET /api/teams/events/ev-1': () => ({ body: makeTeams([makeTeam()]) }),
      'POST /api/teams/team-1/approve': () => ({ body: makeTeam({ status: 'approved' }) }),
    })
    await userEvent.click(await screen.findByRole('button', { name: 'Approve Lamplight' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Approve team' }))
    expect((await screen.findAllByText(/Lamplight is approved/))[0]).toBeVisible()
    expect(callTo(mock, '/api/teams/team-1/approve').body).toEqual({ reason: null })
  })

  it('rejecting needs a reason, which goes to the leader', async () => {
    const { mock } = renderAt('/events/ev-1', manager, {
      'GET /api/events/ev-1': () => ({ body: makeEvent() }),
      'GET /api/teams/events/ev-1': () => ({ body: makeTeams([makeTeam()]) }),
      'POST /api/teams/team-1/reject': () => ({
        body: makeTeam({ status: 'rejected', decision_reason: 'Add your project summary.' }),
      }),
    })
    await userEvent.click(await screen.findByRole('button', { name: 'Reject Lamplight' }))
    const dialog = await screen.findByRole('dialog', { name: 'Reject Lamplight?' })
    const reason = within(dialog).getByLabelText(/^Reason/)
    await userEvent.type(reason, 'no')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Reject team' }))
    expect(reason).toHaveAttribute('aria-invalid', 'true')
    expect(reason).toHaveAccessibleDescription(/Tell the team leader why/)
    expect(callTo(mock, '/api/teams/team-1/reject').count).toBe(0)

    await userEvent.clear(reason)
    await userEvent.type(reason, 'Add your project summary.')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Reject team' }))
    expect(
      await screen.findByText("Lamplight was rejected. We've emailed the team leader your reason."),
    ).toBeVisible()
    expect(callTo(mock, '/api/teams/team-1/reject').body).toEqual({
      reason: 'Add your project summary.',
    })
  })

  it("keeps the dialog open with the API's words when it refuses", async () => {
    renderAt('/events/ev-1', manager, {
      'GET /api/events/ev-1': () => ({ body: makeEvent() }),
      'GET /api/teams/events/ev-1': () => ({ body: makeTeams([REJECTED]) }),
      'POST /api/teams/team-3/approve': () => ({
        status: 409,
        body: {
          detail: {
            code: 'event_full',
            message: 'Build Night Beirut already has as many approved teams as it can take (10).',
          },
        },
      }),
    })
    await userEvent.click(await screen.findByRole('button', { name: 'Approve Harbor' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Approve team' }))
    const dialog = screen.getByRole('dialog')
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      'already has as many approved teams as it can take (10)',
    )
  })

  it('after the event ends there is nothing to decide', async () => {
    renderAt('/events/ev-1', manager, {
      'GET /api/events/ev-1': () => ({ body: makeEvent({ status: 'ended' }) }),
      'GET /api/teams/events/ev-1': () => ({
        body: makeTeams([makeTeam()], { decisions_open: false }),
      }),
    })
    expect(
      await screen.findByText("This event has ended, so teams can't be approved or rejected."),
    ).toBeVisible()
    expect((await row('team-1')).queryByRole('button', { name: /Approve|Reject/ })).toBeNull()
  })

  it('an event without teams says where they will appear', async () => {
    renderAt('/events/ev-1', manager, {
      'GET /api/events/ev-1': () => ({ body: makeEvent({ auto_approve_teams: true }) }),
      'GET /api/teams/events/ev-1': () => ({ body: makeTeams([], { auto_approve_teams: true }) }),
    })
    expect(await screen.findByRole('heading', { name: 'No teams yet' })).toBeVisible()
    expect(screen.getByText(/approved automatically as they register, up to 10/)).toBeVisible()
    await userEvent.click(screen.getByRole('tab', { name: 'Schedule' }))
    expect(await screen.findByText('Automatic, up to the most teams')).toBeVisible()
  })

  it('an auto-approved team says so', async () => {
    renderAt('/events/ev-1', manager, {
      'GET /api/events/ev-1': () => ({ body: makeEvent({ auto_approve_teams: true }) }),
      'GET /api/teams/events/ev-1': () => ({
        body: makeTeams([
          makeTeam({ status: 'approved', decided_at: '2030-01-02T10:00:00Z', auto_approved: true }),
        ]),
      }),
    })
    expect(await (await row('team-1')).findByText(/Approved automatically/)).toBeVisible()
  })
})

describe('auto-approve setting', () => {
  it('is off for a new event and can be switched on', async () => {
    const { mock } = renderAt('/events/new', signedIn({ roles: ['event-manager'] }), {
      'GET /api/events/defaults': () => ({ body: { timezone: 'UTC' } }),
      'POST /api/events': () => ({ status: 201, body: makeEvent({ auto_approve_teams: true }) }),
      'GET /api/events/ev-1': () => ({ body: makeEvent({ auto_approve_teams: true }) }),
      'GET /api/teams/events/ev-1': () => ({ body: makeTeams([]) }),
    })
    await screen.findByLabelText(/^Event name/)
    const toggle = screen.getByRole('checkbox', { name: 'Approve teams automatically' })
    expect(toggle).not.toBeChecked()
    expect(toggle).toHaveAccessibleDescription(/up to the most teams above/)
    await userEvent.type(screen.getByLabelText(/^Event name/), 'Build Night Beirut')
    for (const [label, value] of [
      ['Starts', '2030-03-10T18:00'],
      ['Building starts', '2030-03-10T18:30'],
      ['Ends', '2030-03-11T00:00'],
      ['AI access opens', '2030-03-10T18:00'],
      ['AI access closes', '2030-03-10T23:30'],
    ] as const) {
      const field = screen.getByLabelText(new RegExp(`^${label}`))
      await userEvent.clear(field)
      await userEvent.type(field, value)
    }
    await userEvent.click(toggle)
    await userEvent.click(screen.getByRole('button', { name: 'Create event' }))
    expect(await screen.findByText('Event created')).toBeVisible()
    expect(callTo(mock, '/api/events').body).toMatchObject({ auto_approve_teams: true })
  })

  it('edit sends only the toggle when that is all that changed', async () => {
    const event = makeEvent()
    const { mock } = renderAt('/events/ev-1/edit', manager, {
      'GET /api/events/ev-1': () => ({ body: event }),
      'PATCH /api/events/ev-1': () => ({ body: { ...event, auto_approve_teams: true } }),
      'GET /api/teams/events/ev-1': () => ({ body: makeTeams([]) }),
    })
    await userEvent.click(
      await screen.findByRole('checkbox', { name: 'Approve teams automatically' }),
    )
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByText('Changes saved')).toBeVisible()
    const patch = mock.mock.calls.find(([, init]) => init?.method === 'PATCH')?.[1]
    expect(JSON.parse(typeof patch?.body === 'string' ? patch.body : '')).toEqual({
      auto_approve_teams: true,
    })
  })
})

describe('Miro mode setting (E08.S1)', () => {
  const admin = signedIn({ roles: ['admin'] })

  it('an admin on a server that allows it can pick one shared board, with a warning', async () => {
    const event = makeEvent({ miro_frame_mode_allowed: true })
    const { mock } = renderAt('/events/ev-1/edit', admin, {
      'GET /api/events/ev-1': () => ({ body: event }),
      'PATCH /api/events/ev-1': () => ({ body: { ...event, miro_mode: 'frame_per_team' } }),
      'GET /api/teams/events/ev-1': () => ({ body: makeTeams([]) }),
    })
    const select = await screen.findByRole('combobox', { name: 'Miro boards' })
    expect(select).toHaveValue('board_per_team')
    expect(select).toHaveAccessibleDescription(/only if FaithTech's Miro plan/)
    expect(screen.queryByText(/Every team can see and edit every other team's frame/)).toBeNull()
    await userEvent.selectOptions(select, 'frame_per_team')
    expect(screen.getByText("Every team can see and edit every other team's frame.")).toBeVisible()
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByText('Changes saved')).toBeVisible()
    const patch = mock.mock.calls.find(([, init]) => init?.method === 'PATCH')?.[1]
    expect(JSON.parse(typeof patch?.body === 'string' ? patch.body : '')).toEqual({
      miro_mode: 'frame_per_team',
    })
  })

  it('an event manager, or a server that only allows boards, gets no choice', async () => {
    for (const [who, allowed] of [
      [manager, true],
      [admin, false],
    ] as const) {
      const { unmount } = renderAt('/events/ev-1/edit', who, {
        'GET /api/events/ev-1': () => ({ body: makeEvent({ miro_frame_mode_allowed: allowed }) }),
        'GET /api/teams/events/ev-1': () => ({ body: makeTeams([]) }),
      })
      expect(await screen.findByText('A board for each team')).toBeVisible()
      expect(screen.queryByRole('combobox', { name: 'Miro boards' })).toBeNull()
      unmount()
      vi.unstubAllGlobals()
    }
  })
})
