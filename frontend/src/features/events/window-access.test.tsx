import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, expectTypeOf, it, vi } from 'vitest'

import type { paths } from '../../api/client'
import { applyRouteGuards } from '../../app/auth/guards'
import { callTo, signedIn, stubApi, type Reply } from '../../app/auth/testing'
import type { SessionState } from '../../app/auth/session'
import { axePage } from '../../test/axe'
import type { EventAccess, EventItem, EventTeam, MemberAccess, TeamAccess } from './api'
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
    status: 'open',
    locked_fields: ['starts_at'],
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

const TEAM: EventTeam = {
  id: 'team-1',
  name: 'Lamplight',
  status: 'approved',
  leader_name: 'Lina Haddad',
  members: 2,
  builders: 2,
  created_at: '2030-01-02T10:00:00Z',
  decided_at: '2030-01-03T10:00:00Z',
  decided_by_name: 'Sam Manager',
  auto_approved: false,
  decision_reason: null,
  withdrawn_at: null,
}

const PAUSED = {
  suspended_at: '2030-03-10T18:15:00Z',
  suspended_by_name: 'Sam Manager',
  reason: 'Shared their token',
}

function member(overrides: Partial<MemberAccess>): MemberAccess {
  return {
    user_id: 'u-maya',
    display_name: 'Maya',
    role: 'member',
    is_builder: true,
    suspension: null,
    ...overrides,
  }
}

function access(
  team: Partial<TeamAccess> = {},
  offTeam: EventAccess['off_team'] = [],
): EventAccess {
  return {
    event_id: 'ev-1',
    off_team: offTeam,
    teams: [
      {
        team_id: 'team-1',
        name: 'Lamplight',
        status: 'approved',
        suspension: null,
        members: [
          member({ user_id: 'u-lina', display_name: 'Lina Haddad', role: 'leader' }),
          member({}),
        ],
        ...team,
      },
    ],
  }
}

function teamsBody() {
  return {
    event_id: 'ev-1',
    max_teams: 10,
    approved: 1,
    pending: 0,
    auto_approve_teams: false,
    decisions_open: true,
    teams: [TEAM],
  }
}

function renderAt(
  session: SessionState,
  api: Record<string, () => Reply>,
  path = '/events/ev-1?tab=schedule',
) {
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
  return { mock, ...view }
}

describe('API contract', () => {
  it('the window and access paths are in the OpenAPI document', () => {
    expectTypeOf<paths>().toHaveProperty('/api/events/{event_id}/window/close')
    expectTypeOf<paths>().toHaveProperty('/api/events/{event_id}/window/extend')
    expectTypeOf<paths>().toHaveProperty('/api/events/{event_id}/access')
    expectTypeOf<paths>().toHaveProperty('/api/events/{event_id}/teams/{team_id}/suspend')
    expectTypeOf<paths>().toHaveProperty(
      '/api/events/{event_id}/teams/{team_id}/members/{user_id}/restore',
    )
  })
})

describe('AI access window (EVT-03)', () => {
  it('closes AI access now, with an optional reason, and says builders see "event closed"', async () => {
    let event = makeEvent()
    const { mock, container } = renderAt(manager, {
      'GET /api/events/ev-1': () => ({ body: event }),
      'POST /api/events/ev-1/window/close': () => {
        event = makeEvent({
          status: 'ended',
          window_closes_at: '2030-03-10T19:00:00Z',
          window_closed_early_at: '2030-03-10T19:00:00Z',
        })
        return { body: event }
      },
    })
    expect(await screen.findByTestId('window-state')).toHaveTextContent(
      'Builders can use Claude until Sun, 10 Mar 2030, 23:30.',
    )
    expect(await axePage(container)).toHaveNoViolations()

    await userEvent.click(screen.getByRole('button', { name: 'Close AI access now' }))
    const dialog = await screen.findByRole('dialog', {
      name: 'Close AI access for Build Night Beirut now?',
    })
    expect(await axePage(container)).toHaveNoViolations()
    await userEvent.type(within(dialog).getByLabelText(/Reason/), 'Venue is closing')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Close AI access' }))

    expect(await screen.findByText(/Builders see "event closed"/)).toBeVisible()
    expect(callTo(mock, '/api/events/ev-1/window/close').body).toEqual({
      reason: 'Venue is closing',
    })
    expect(screen.getByTestId('window-state')).toHaveTextContent(
      'You closed AI access early, Sun, 10 Mar 2030, 21:00.',
    )
    expect(screen.getByText('AI access closed early')).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Close AI access now' })).toBeNull()
  })

  it('reopens after an early close at a time in the event time zone, and shows API problems', async () => {
    let calls = 0
    const closed = makeEvent({
      status: 'ended',
      window_closes_at: '2030-03-10T19:00:00Z',
      window_closed_early_at: '2030-03-10T19:00:00Z',
    })
    const { mock, container } = renderAt(manager, {
      'GET /api/events/ev-1': () => ({ body: closed }),
      'POST /api/events/ev-1/window/extend': () => {
        calls += 1
        if (calls === 1)
          return {
            status: 422,
            body: {
              detail: {
                code: 'invalid_window',
                message: 'too late',
                fields: {
                  closes_at: 'AI access can stay open at most 24 hours after the event ends.',
                },
              },
            },
          }
        return {
          body: makeEvent({ window_closes_at: '2030-03-10T21:00:00Z', status: 'open' }),
        }
      },
    })
    await userEvent.click(await screen.findByRole('button', { name: 'Reopen AI access' }))
    const dialog = await screen.findByRole('dialog', {
      name: 'Reopen AI access for Build Night Beirut',
    })
    const when = within(dialog).getByLabelText(/Close AI access at/)
    expect(when).toHaveValue('2030-03-10T22:00') // an hour after it closed, Beirut time
    expect(await axePage(container)).toHaveNoViolations()
    await userEvent.clear(when)
    await userEvent.type(when, '2030-03-10T23:00')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Reopen AI access' }))
    expect(await within(dialog).findByText(/at most 24 hours after the event ends/)).toBeVisible()
    expect(callTo(mock, '/api/events/ev-1/window/extend').body).toEqual({
      closes_at: '2030-03-10T21:00:00.000Z',
      reason: null,
    })
    await userEvent.click(within(dialog).getByRole('button', { name: 'Reopen AI access' }))
    expect(
      await screen.findByText(/AI access now stays open until Sun, 10 Mar 2030, 23:00/),
    ).toBeVisible()
  })

  it('refuses a time that is not later, before asking the API', async () => {
    const { mock } = renderAt(manager, {
      'GET /api/events/ev-1': () => ({ body: makeEvent() }),
    })
    await userEvent.click(await screen.findByRole('button', { name: 'Keep AI access open longer' }))
    const dialog = await screen.findByRole('dialog')
    const when = within(dialog).getByLabelText(/Close AI access at/)
    await userEvent.clear(when)
    await userEvent.type(when, '2030-03-10T20:00')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save new closing time' }))
    expect(
      await within(dialog).findByText('Pick a time later than when AI access closes now.'),
    ).toBeVisible()
    expect(callTo(mock, '/api/events/ev-1/window/extend').count).toBe(0)
  })

  it('has no AI access controls before AI access opens', async () => {
    renderAt(manager, {
      'GET /api/events/ev-1': () => ({
        body: makeEvent({ status: 'upcoming', locked_fields: [] }),
      }),
    })
    expect(await screen.findByRole('heading', { name: 'Build Night Beirut' })).toBeVisible()
    expect(screen.queryByRole('heading', { name: 'AI access' })).toBeNull()
  })
})

describe('suspend and restore (GW-08)', () => {
  it('suspends a whole team with a reason, then shows who paused it and offers restore', async () => {
    let state = access()
    const { mock, container } = renderAt(
      manager,
      {
        'GET /api/events/ev-1': () => ({ body: makeEvent() }),
        'GET /api/teams/events/ev-1': () => ({ body: teamsBody() }),
        'GET /api/events/ev-1/access': () => ({ body: state }),
        'POST /api/events/ev-1/teams/team-1/suspend': () => {
          state = access({ suspension: PAUSED })
          return { body: { changed: true, access: state } }
        },
      },
      '/events/ev-1',
    )
    const marker = await screen.findByTestId('team-row-team-1')
    const row = within(marker.closest('tr') ?? marker)
    // Suspending a whole team is in its "…" menu.
    await userEvent.click(await row.findByRole('button', { name: 'More for Lamplight' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Pause AI…' }))
    const dialog = await screen.findByRole('dialog', { name: 'Pause AI for Lamplight?' })
    expect(dialog).toHaveTextContent('every builder on Lamplight')
    expect(dialog).toHaveTextContent(
      'Visible to managers; deleted when the pause is lifted or the account is deleted.',
    )
    expect(await axePage(container)).toHaveNoViolations()
    await userEvent.type(within(dialog).getByLabelText(/Reason/), 'Shared their token')
    // A whole team loses AI: type its name first (#36).
    const pause = within(dialog).getByRole('button', { name: 'Pause AI' })
    expect(pause).toBeDisabled()
    await userEvent.type(within(dialog).getByLabelText(/Type Lamplight to confirm/), 'Lamplight')
    await userEvent.click(pause)

    expect(await screen.findByText(/AI is paused for every builder on Lamplight/)).toBeVisible()
    expect(callTo(mock, '/api/events/ev-1/teams/team-1/suspend').body).toEqual({
      reason: 'Shared their token',
    })
    expect(await row.findByText('AI paused')).toBeVisible()
    expect(
      row.getByText('Paused by Sam Manager, Sun, 10 Mar 2030, 20:15. Reason: Shared their token'),
    ).toBeVisible()
    await userEvent.click(row.getByRole('button', { name: 'More for Lamplight' }))
    expect(await screen.findByRole('menuitem', { name: 'Restore AI…' })).toBeVisible()
    await userEvent.keyboard('{Escape}')
    expect(await axePage(container)).toHaveNoViolations()
  })

  it("lists a team's members on demand and suspends or restores one builder", async () => {
    let state = access()
    const { mock, container } = renderAt(
      manager,
      {
        'GET /api/events/ev-1': () => ({ body: makeEvent() }),
        'GET /api/teams/events/ev-1': () => ({ body: teamsBody() }),
        'GET /api/events/ev-1/access': () => ({ body: state }),
        'POST /api/events/ev-1/teams/team-1/members/u-maya/suspend': () => {
          state = access({
            members: [
              member({ user_id: 'u-lina', display_name: 'Lina Haddad', role: 'leader' }),
              member({ suspension: { ...PAUSED, reason: null } }),
            ],
          })
          return { body: { changed: true, access: state } }
        },
        'POST /api/events/ev-1/teams/team-1/members/u-maya/restore': () => {
          state = access()
          return { body: { changed: true, access: state } }
        },
      },
      '/events/ev-1',
    )
    // Opening the team shows its members in a side panel.
    await userEvent.click(await screen.findByRole('button', { name: 'Lamplight' }))
    expect(await screen.findByRole('dialog', { name: 'Lamplight' })).toBeVisible()
    const maya = within(await screen.findByTestId('member-u-maya'))
    expect(maya.getByText('Member, builder')).toBeVisible()
    expect(
      within(screen.getByTestId('member-u-lina')).getByText('Team leader, builder'),
    ).toBeVisible()
    expect(await axePage(container)).toHaveNoViolations()

    await userEvent.click(maya.getByRole('button', { name: 'Pause AI for Maya' }))
    const dialog = await screen.findByRole('dialog', { name: 'Pause AI for Maya?' })
    expect(dialog).toHaveTextContent('stays paused for this whole event')
    expect(await axePage(container)).toHaveNoViolations()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Pause AI' }))
    expect(callTo(mock, '/api/events/ev-1/teams/team-1/members/u-maya/suspend').body).toEqual({
      reason: null,
    })
    expect(await maya.findByText('AI paused')).toBeVisible()

    await userEvent.click(maya.getByRole('button', { name: 'Restore AI for Maya' }))
    const restore = await screen.findByRole('dialog', { name: 'Restore AI for Maya?' })
    expect(within(restore).queryByLabelText(/Reason/)).toBeNull()
    await userEvent.click(within(restore).getByRole('button', { name: 'Restore AI' }))
    expect(await screen.findByText('AI is back on for Maya.')).toBeVisible()
    expect(callTo(mock, '/api/events/ev-1/teams/team-1/members/u-maya/restore').count).toBe(1)
  })

  it('keeps the dialog open with plain words when the API refuses', async () => {
    renderAt(
      manager,
      {
        'GET /api/events/ev-1': () => ({ body: makeEvent() }),
        'GET /api/teams/events/ev-1': () => ({ body: teamsBody() }),
        'GET /api/events/ev-1/access': () => ({ body: access() }),
        'POST /api/events/ev-1/teams/team-1/suspend': () => ({
          status: 404,
          body: {
            detail: { code: 'team_not_found', message: "We can't find that team in this event." },
          },
        }),
      },
      '/events/ev-1',
    )
    await userEvent.click(await screen.findByRole('button', { name: 'More for Lamplight' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Pause AI…' }))
    const dialog = await screen.findByRole('dialog')
    await userEvent.type(within(dialog).getByLabelText(/Type Lamplight to confirm/), 'Lamplight')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Pause AI' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      "We can't find that team in this event.",
    )
  })

  it('lists people who left their team while paused, and restores them', async () => {
    let state = access({}, [
      { user_id: 'u-omar', display_name: 'Omar', team_id: 'team-1', suspension: PAUSED },
    ])
    const { mock, container } = renderAt(
      manager,
      {
        'GET /api/events/ev-1': () => ({ body: makeEvent() }),
        'GET /api/teams/events/ev-1': () => ({ body: teamsBody() }),
        'GET /api/events/ev-1/access': () => ({ body: state }),
        'POST /api/events/ev-1/teams/team-1/members/u-omar/restore': () => {
          state = access()
          return { body: { changed: true, access: state } }
        },
      },
      '/events/ev-1',
    )
    const omar = within(await screen.findByTestId('off-team-u-omar'))
    expect(screen.getByRole('heading', { name: 'Paused, not on a team now' })).toBeVisible()
    expect(omar.getByText('AI paused')).toBeVisible()
    await userEvent.click(omar.getByRole('button', { name: 'Restore AI for Omar' }))
    const dialog = await screen.findByRole('dialog', { name: 'Restore AI for Omar?' })
    expect(await axePage(container)).toHaveNoViolations()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Restore AI' }))
    expect(await screen.findByText('AI is back on for Omar.')).toBeVisible()
    expect(callTo(mock, '/api/events/ev-1/teams/team-1/members/u-omar/restore').count).toBe(1)
    expect(screen.queryByTestId('off-team-u-omar')).toBeNull()
  })
})

describe('spend cap after AI access opens (R-20, #32)', () => {
  it('an event manager sees why the cap can only go down, and raising it is caught before saving', async () => {
    const opened = makeEvent({
      starts_at: '2020-03-10T16:00:00Z',
      ends_at: '2020-03-10T22:00:00Z',
      build_starts_at: '2020-03-10T16:30:00Z',
      window_opens_at: '2020-03-10T16:00:00Z',
      window_closes_at: '2020-03-10T21:30:00Z',
      locked_fields: ['starts_at', 'window_opens_at'],
    })
    const { mock } = renderAt(
      manager,
      { 'GET /api/events/ev-1': () => ({ body: opened }) },
      '/events/ev-1/edit',
    )
    const cap = await screen.findByLabelText(/Spend cap per team/)
    expect(
      screen.getByText(
        'AI access has opened, so only an admin can raise the spend cap. You can still lower it.',
      ),
    ).toBeVisible()
    await userEvent.clear(cap)
    await userEvent.type(cap, '80')
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(
      await screen.findAllByText('Only an admin can raise this now. You can still lower it.'),
    ).not.toHaveLength(0)
    expect(callTo(mock, '/api/events/ev-1').count).toBe(1)
  })

  it('an admin may still raise it', async () => {
    const admin = signedIn({ roles: ['admin', 'participant'] })
    const opened = makeEvent({
      starts_at: '2020-03-10T16:00:00Z',
      ends_at: '2020-03-10T22:00:00Z',
      build_starts_at: '2020-03-10T16:30:00Z',
      window_opens_at: '2020-03-10T16:00:00Z',
      window_closes_at: '2020-03-10T21:30:00Z',
      locked_fields: ['starts_at', 'window_opens_at'],
    })
    renderAt(admin, { 'GET /api/events/ev-1': () => ({ body: opened }) }, '/events/ev-1/edit')
    await screen.findByLabelText(/Spend cap per team/)
    expect(screen.queryByText(/only an admin can raise the spend cap/)).toBeNull()
  })
})
