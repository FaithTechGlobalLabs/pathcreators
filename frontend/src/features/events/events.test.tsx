import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, expectTypeOf, it, vi } from 'vitest'

import type { paths } from '../../api/client'
import { applyRouteGuards } from '../../app/auth/guards'
import { callTo, CSRF, problem, signedIn, stubApi, type Reply } from '../../app/auth/testing'
import type { SessionState } from '../../app/auth/session'
import { axePage } from '../../test/axe'
import type { Capacity, EventItem } from './api'
import { toEventChanges, type EventFormValues } from './form'
import { isoToWallTime, wallTimeToIso, wallTimeToInstant } from './timezone'
import { nav } from './nav'
import { routes } from './routes'
import { TestToaster } from './testing'

afterEach(() => {
  vi.unstubAllGlobals()
})

const manager = signedIn({ roles: ['event-manager', 'participant'] })
const scopedManager = signedIn({
  roles: ['participant'],
  event_roles: [{ event_id: 'ev-1', role: 'event-manager' }],
})

const okCapacity: Capacity = {
  status: 'ok',
  source: 'settings',
  peak_factor: 2,
  overlapping_events: 0,
  checks: [
    {
      service: 'ai',
      measure: 'concurrent_builders',
      label: 'Builders using AI at the same time',
      expected: 60,
      available: 100,
      percent: 60,
      status: 'ok',
    },
  ],
}

const overCapacity: Capacity = {
  status: 'warning',
  source: 'settings',
  peak_factor: 2,
  overlapping_events: 1,
  checks: [
    {
      service: 'ai',
      measure: 'concurrent_builders',
      label: 'Builders using AI at the same time',
      expected: 1200,
      available: 100,
      percent: 1200,
      status: 'over',
    },
    {
      service: 'design',
      measure: 'requests_per_hour',
      label: 'Design searches per hour (Mobbin)',
      expected: 40000,
      available: null,
      percent: null,
      status: 'unknown',
    },
  ],
}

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
    capacity: okCapacity,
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

function setValue(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(new RegExp(`^${label}`)), { target: { value } })
}

/** A valid build night, typed in the event's time zone. */
function fillTimes() {
  setValue('Starts', '2030-03-10T18:00')
  setValue('Building starts', '2030-03-10T18:30')
  setValue('Ends', '2030-03-11T00:00')
  setValue('AI access opens', '2030-03-10T18:00')
  setValue('AI access closes', '2030-03-10T23:30')
}

function patchBody(mock: ReturnType<typeof stubApi>): unknown {
  const patch = mock.mock.calls.find(([, init]) => init?.method === 'PATCH')?.[1]
  return JSON.parse(typeof patch?.body === 'string' ? patch.body : '')
}

const LOCKED = [
  'timezone',
  'starts_at',
  'ends_at',
  'build_starts_at',
  'window_opens_at',
  'window_closes_at',
  'default_quotas.ai_tokens',
  'default_quotas.ai_requests',
  'default_quotas.design_requests',
]

describe('API contract', () => {
  it('the paths the events screens call are in the OpenAPI document', () => {
    expectTypeOf<paths>().toHaveProperty('/api/events')
    expectTypeOf<paths>().toHaveProperty('/api/events/{event_id}')
    expectTypeOf<paths>().toHaveProperty('/api/events/{event_id}/audit')
  })
})

describe('events list', () => {
  it('lists events with their status and a capacity warning, with no axe violations', async () => {
    const { container } = renderAt('/events', manager, {
      'GET /api/events': () => ({
        body: [
          makeEvent(),
          makeEvent({
            id: 'ev-2',
            name: 'Build Night Amman',
            capacity: overCapacity,
            counts: {
              teams: { pending: 2, approved: 3, rejected: 0, withdrawn: 1 },
              members: 17,
              builders: 6,
              attention: {
                pending_approvals: 2,
                open_help_requests: 1,
                unassigned_help_requests: 0,
                total: 3,
              },
            },
          }),
        ],
      }),
    })
    const list = await screen.findByRole('list', { name: 'Your events' })
    const [first, second] = within(list).getAllByRole('listitem')
    if (!first || !second) throw new Error('expected two event rows')
    expect(within(first).getByRole('link', { name: 'Build Night Beirut' })).toHaveAttribute(
      'href',
      '/events/ev-1',
    )
    // Capacity is only mentioned when it is a problem.
    expect(within(first).queryByText(/capacity/i)).toBeNull()
    expect(within(second).getByText('Over capacity')).toBeVisible()
    // What needs the manager, and how full it is, from the event's counts.
    expect(within(first).queryByText(/waiting for approval/)).toBeNull()
    expect(within(second).getByText('2 waiting for approval')).toBeVisible()
    expect(within(second).getByText('1 open help request')).toBeVisible()
    expect(within(second).getByText('17 people')).toBeInTheDocument()
    // Grouped: both are upcoming, and that group is shown.
    expect(screen.getByRole('radio', { name: /Upcoming/ })).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByRole('link', { name: 'New event' })).toHaveAttribute('href', '/events/new')
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('an empty list says what to do next', async () => {
    renderAt('/events', manager, { 'GET /api/events': () => ({ body: [] }) })
    expect(await screen.findByRole('heading', { name: 'No events yet' })).toBeVisible()
    expect(screen.getAllByRole('link', { name: 'New event' })[0]).toBeVisible()
  })

  it('a manager of one event cannot create events', async () => {
    renderAt('/events', scopedManager, { 'GET /api/events': () => ({ body: [] }) })
    expect(await screen.findByText(/Ask a FaithTech admin to add you to one/)).toBeVisible()
    expect(screen.queryByRole('link', { name: 'New event' })).toBeNull()
  })

  it('participants cannot open the events pages', async () => {
    renderAt('/events', signedIn())
    expect(await screen.findByRole('heading', { name: "You can't open this page" })).toBeVisible()
  })
})

describe('create an event', () => {
  it('checks dates and the AI access window next to each field', async () => {
    const { container, mock } = renderAt('/events/new', manager)
    await screen.findByLabelText(/^Event name/)
    setValue('Event name', 'Build Night Beirut')
    setValue('Starts', '2030-03-10T18:00')
    setValue('Building starts', '2030-03-10T17:00')
    setValue('Ends', '2030-03-10T17:30')
    setValue('AI access opens', '2030-03-10T19:00')
    setValue('AI access closes', '2030-03-10T18:30')
    await userEvent.click(screen.getByRole('button', { name: 'Create event' }))

    expect(await screen.findByText('Not quite ready: 4 fields need attention.')).toBeVisible()
    expect(screen.getByLabelText(/^Ends/)).toHaveAccessibleDescription(
      'The event has to end after it starts.',
    )
    expect(screen.getByLabelText(/^Building starts/)).toHaveAccessibleDescription(
      /Building has to start during the event/,
    )
    expect(screen.getByLabelText(/^AI access opens/)).toHaveAccessibleDescription(
      /AI access has to open by the time building starts/,
    )
    expect(screen.getByLabelText(/^AI access closes/)).toHaveAccessibleDescription(
      'AI access has to close after it opens.',
    )
    expect(screen.getByLabelText(/^Ends/)).toHaveAttribute('aria-invalid', 'true')
    expect(callTo(mock, '/api/events').count).toBe(0)
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('creates the event in its own time zone, then shows the capacity warning', async () => {
    const created = makeEvent({ max_teams: 200, capacity: overCapacity })
    const { mock, router } = renderAt('/events/new', manager, {
      'GET /api/events/defaults': () => ({ body: { timezone: 'Europe/London' } }),
      'POST /api/events': () => ({ status: 201, body: created }),
      'GET /api/events/ev-1': () => ({ body: created }),
    })
    await screen.findByLabelText(/^Event name/)
    expect(screen.getByLabelText(/^Time zone/)).toHaveValue('Europe/London')
    await userEvent.selectOptions(screen.getByLabelText(/^Time zone/), 'Asia/Beirut')
    expect(screen.getByTestId('time-zone-note')).toHaveTextContent(
      "Times are in the event's time zone (Asia/Beirut).",
    )
    fillTimes()
    setValue('Event name', '  Build Night   Beirut ')
    const teams = screen.getByLabelText(/^Most teams/)
    await userEvent.clear(teams)
    await userEvent.type(teams, '200')
    await userEvent.click(screen.getByRole('button', { name: 'Create event' }))

    expect(await screen.findByText('Event created')).toBeVisible()
    expect(router.state.location.pathname).toBe('/events/ev-1')
    expect(screen.getByTestId('capacity-note')).toHaveTextContent(/may need more than/)
    await userEvent.click(screen.getByRole('tab', { name: 'Budget' }))
    const warning = await screen.findByTestId('capacity-warning')
    expect(warning).toHaveTextContent(
      'Builders using AI at the same time: 1,200 needed, 100 available (1,200%).',
    )
    expect(warning).toHaveTextContent("Capacity isn't set for: Design searches per hour (Mobbin).")
    expect(warning).toHaveTextContent('busiest hour is 2× the average')
    expect(warning).toHaveTextContent('1 other event whose AI access is open at the same time')
    expect(warning).toHaveTextContent('You can still save and run it.')

    const call = callTo(mock, '/api/events')
    expect(call.headers.get('X-CSRF-Token')).toBe(CSRF)
    // Beirut is UTC+2 in March 2030: 18:00 there is 16:00 UTC.
    expect(call.body).toEqual({
      name: 'Build Night Beirut',
      timezone: 'Asia/Beirut',
      starts_at: '2030-03-10T16:00:00.000Z',
      ends_at: '2030-03-10T22:00:00.000Z',
      build_starts_at: '2030-03-10T16:30:00.000Z',
      window_opens_at: '2030-03-10T16:00:00.000Z',
      window_closes_at: '2030-03-10T21:30:00.000Z',
      max_teams: 200,
      max_team_size: 6,
      default_quotas: { ai_tokens: 2_000_000, ai_requests: 2_000, design_requests: 200 },
      spend_cap_usd: 50,
      auto_approve_teams: false,
      miro_mode: 'board_per_team',
    })
  })

  it('shows what the API said when it refuses', async () => {
    renderAt('/events/new', manager, { 'POST /api/events': () => problem(403, 'forbidden') })
    await screen.findByLabelText(/^Event name/)
    setValue('Event name', 'Build Night Beirut')
    fillTimes()
    await userEvent.click(screen.getByRole('button', { name: 'Create event' }))
    expect(await screen.findByText(/Your account can't do this/)).toBeVisible()
  })

  it("shows the API's field messages next to their fields", async () => {
    renderAt('/events/new', manager, {
      'POST /api/events': () => ({
        status: 422,
        body: {
          detail: {
            code: 'invalid_event',
            message: '2 fields need attention.',
            fields: {
              window_closes_at: 'AI access has to close by the time the event ends.',
              'default_quotas.ai_tokens': 'AI tokens per team has to be between 0 and 10.',
            },
          },
        },
      }),
    })
    await screen.findByLabelText(/^Event name/)
    setValue('Event name', 'Build Night Beirut')
    fillTimes()
    await userEvent.click(screen.getByRole('button', { name: 'Create event' }))
    expect(
      await screen.findByText(/2 fields need attention. Each one is marked below./),
    ).toBeVisible()
    expect(screen.getByLabelText(/^AI access closes/)).toHaveAccessibleDescription(
      'AI access has to close by the time the event ends.',
    )
    expect(screen.getByLabelText(/^AI tokens per team/)).toHaveAccessibleDescription(
      /For the whole event.*between 0 and 10/,
    )
  })

  it('a manager of one event is told who can create events', async () => {
    renderAt('/events/new', scopedManager)
    expect(await screen.findByText(/Only FaithTech admins and organisers/)).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Create event' })).toBeNull()
  })
})

describe('one event', () => {
  it('shows the details and capacity, with no axe violations', async () => {
    const { container } = renderAt('/events/ev-1', manager, {
      'GET /api/events/ev-1': () => ({ body: makeEvent() }),
    })
    expect(await screen.findByRole('heading', { name: 'Build Night Beirut' })).toBeVisible()
    // Teams first; the stat strip has the numbers.
    expect(screen.getByRole('tab', { name: /Teams/ })).toHaveAttribute('aria-selected', 'true')
    expect(within(screen.getByTestId('event-stats')).getByText('$50')).toBeVisible()
    await userEvent.click(screen.getByRole('tab', { name: 'Schedule' }))
    expect(await screen.findByText('Up to 10 teams of up to 6 people')).toBeVisible()
    await userEvent.click(screen.getByRole('tab', { name: 'Budget' }))
    expect(await screen.findByTestId('capacity-ok')).toBeVisible()
    expect(screen.getByRole('link', { name: 'Edit event' })).toHaveAttribute(
      'href',
      '/events/ev-1/edit',
    )
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('once AI access opens, the page says what is locked', async () => {
    renderAt('/events/ev-1?tab=schedule', manager, {
      'GET /api/events/ev-1': () => ({
        body: makeEvent({ status: 'open', locked_fields: LOCKED }),
      }),
    })
    expect(await screen.findByText("Some of this event's setup is locked.")).toBeVisible()
    expect(screen.getByTestId('ai-access-line')).toHaveTextContent(/^AI (opens|open until|closed)/)
    expect(screen.getByRole('link', { name: 'Edit event' })).toBeVisible()
    expect(screen.getByTestId('time-zone-note')).toHaveTextContent('Asia/Beirut')
  })

  it('shows times in the event time zone', async () => {
    renderAt('/events/ev-1?tab=schedule', manager, {
      'GET /api/events/ev-1': () => ({ body: makeEvent() }),
    })
    // 16:00 UTC is 18:00 in Beirut.
    // The schedule lists both the start and AI access opening at that time.
    expect(await screen.findAllByText('Sun, 10 Mar 2030, 18:00')).toHaveLength(2)
    expect(screen.getByText(/Sun 10 Mar, 18:00 – Mon 11 Mar, 00:00 · Beirut time/)).toBeVisible()
  })

  it('edit sends only what changed', async () => {
    const event = makeEvent()
    const { mock } = renderAt('/events/ev-1/edit', manager, {
      'GET /api/events/ev-1': () => ({ body: event }),
      'PATCH /api/events/ev-1': () => ({ body: { ...event, max_teams: 12 } }),
    })
    const teams = await screen.findByLabelText(/^Most teams/)
    expect(screen.getByLabelText(/^Event name/)).toHaveValue('Build Night Beirut')
    expect(screen.getByLabelText(/^Starts/)).toHaveValue('2030-03-10T18:00')
    await userEvent.clear(teams)
    await userEvent.type(teams, '12')
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByText('Changes saved')).toBeVisible()
    expect(patchBody(mock)).toEqual({ max_teams: 12 })
  })

  it('after AI access opens, locked fields are read-only and the rest still save', async () => {
    const event = makeEvent({ status: 'open', locked_fields: LOCKED })
    const { mock } = renderAt('/events/ev-1/edit', manager, {
      'GET /api/events/ev-1': () => ({ body: event }),
      'PATCH /api/events/ev-1': () => ({ body: { ...event, spend_cap_usd: 80 } }),
    })
    const cap = await screen.findByLabelText(/^Spend cap per team/)
    for (const label of ['Starts', 'AI access opens', 'AI tokens per team', 'Time zone']) {
      const field = screen.getByLabelText(new RegExp(`^${label}`))
      expect(field).toHaveAttribute('readonly')
      expect(field).toHaveAccessibleDescription(/Locked: AI access has opened./)
    }
    expect(cap).not.toHaveAttribute('readonly')
    await userEvent.clear(cap)
    await userEvent.type(cap, '80')
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByText('Changes saved')).toBeVisible()
    expect(patchBody(mock)).toEqual({ spend_cap_usd: 80 })
  })
})

describe('form helpers', () => {
  it('turns wall-clock times in a zone into UTC and back', () => {
    expect(wallTimeToIso('2030-03-10T18:00', 'Asia/Beirut')).toBe('2030-03-10T16:00:00.000Z')
    expect(isoToWallTime('2030-03-10T16:00:00Z', 'Asia/Beirut')).toBe('2030-03-10T18:00')
    expect(wallTimeToIso('2030-03-10T18:00', 'UTC')).toBe('2030-03-10T18:00:00.000Z')
    // New York moves its clocks forward at 02:00 on 10 March 2030.
    expect(wallTimeToIso('2030-03-09T18:00', 'America/New_York')).toBe('2030-03-09T23:00:00.000Z')
    expect(wallTimeToIso('2030-03-10T03:30', 'America/New_York')).toBe('2030-03-10T07:30:00.000Z')
    expect(isoToWallTime('2030-03-10T07:30:00Z', 'America/New_York')).toBe('2030-03-10T03:30')
    expect(wallTimeToInstant('2030-03-10', 'UTC')).toBeNaN()
    expect(wallTimeToInstant('2030-03-10T18:00', 'Mars/Olympus')).toBeNaN()
  })

  it('nests quota changes, and a new time zone sends every time', () => {
    const values = {
      name: 'x',
      timezone: 'Asia/Beirut',
      starts_at: '2030-03-10T18:00',
      ends_at: '2030-03-11T00:00',
      build_starts_at: '2030-03-10T18:30',
      window_opens_at: '2030-03-10T18:00',
      window_closes_at: '2030-03-10T23:30',
      max_teams: 1,
      max_team_size: 1,
      ai_tokens: 5,
      ai_requests: 6,
      design_requests: 0,
      spend_cap_usd: 9,
      auto_approve_teams: true,
      miro_mode: 'board_per_team',
    } satisfies EventFormValues
    expect(toEventChanges(values, { ai_tokens: true, design_requests: true })).toEqual({
      default_quotas: { ai_tokens: 5, design_requests: 0 },
    })
    expect(toEventChanges(values, { window_closes_at: true })).toEqual({
      window_closes_at: '2030-03-10T21:30:00.000Z',
    })
    expect(Object.keys(toEventChanges(values, { timezone: true })).sort()).toEqual([
      'build_starts_at',
      'ends_at',
      'starts_at',
      'timezone',
      'window_closes_at',
      'window_opens_at',
    ])
  })
})
