import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, expectTypeOf, it, vi } from 'vitest'

import type { paths } from '../../api/client'
import { applyRouteGuards } from '../../app/auth/guards'
import { problem, signedIn, stubApi, type Reply } from '../../app/auth/testing'
import { axe, axePage } from '../../test/axe'
import { Console } from '../console/Console'
import { consolePanels } from '../console/registry'
import { panel } from '../console/panels/spend'
import type { EventItem } from './api'
import { nav } from './nav'
import { routes } from './routes'
import { TestToaster } from './testing'
import { budget, days, hours, money, type EventSpend, type TeamSpend } from './spend'

afterEach(() => {
  vi.unstubAllGlobals()
})

const EVENT_ID = '11111111-1111-4111-8111-111111111111'
const manager = signedIn({ roles: ['event-manager', 'participant'] })

const summary: EventItem['spend'] = {
  window_hours: 46,
  hosting_hours: 454,
  database_hours: 838,
  fixed_per_team: {
    hosting_usd: 5.0502,
    database_usd: 3.5914,
    ci_usd: 1.68,
    design_usd: 0,
    total_usd: 10.3216,
  },
  ai_budget_per_team_usd: 39.6784,
  min_ai_budget_usd: 1,
  minimum_cap_usd: 12,
  within_cap: true,
  prices_frozen: false,
  estimate: true,
}

function makeEvent(overrides: Partial<EventItem> = {}): EventItem {
  return {
    id: EVENT_ID,
    name: 'Weekend Build Beirut',
    slug: 'weekend-build-beirut',
    timezone: 'Asia/Beirut',
    starts_at: '2030-03-09T08:00:00Z',
    ends_at: '2030-03-11T08:00:00Z',
    build_starts_at: '2030-03-09T09:00:00Z',
    window_opens_at: '2030-03-09T08:00:00Z',
    window_closes_at: '2030-03-11T06:00:00Z',
    window_closed_early_at: null,
    window_latest_close: '2030-03-12T08:00:00Z',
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
    spend: summary,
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

function team(overrides: Partial<TeamSpend> = {}): TeamSpend {
  return {
    team_id: 'team-1',
    team_name: 'Lamplight',
    ai_usd: 12.5,
    ai_budget_usd: 39.6784,
    design_usd: null,
    hosting_usd: 5.0502,
    database_usd: 3.5914,
    ci_usd: 1.68,
    total_usd: 22.8216,
    ceiling_usd: 50,
    database_limit_mb: 1024,
    over_cap: false,
    ...overrides,
  }
}

function makeSpend(teams: TeamSpend[], overrides: Partial<EventSpend> = {}): EventSpend {
  const sum = (pick: (t: TeamSpend) => number) => teams.reduce((n, t) => n + pick(t), 0)
  return {
    event_id: EVENT_ID,
    spend_cap_usd: 50,
    window_hours: 46,
    max_teams: 10,
    budget_line_usd: 500,
    teams,
    totals: {
      ai_usd: sum((t) => t.ai_usd),
      design_usd: null,
      hosting_usd: sum((t) => t.hosting_usd),
      database_usd: sum((t) => t.database_usd),
      ci_usd: sum((t) => t.ci_usd),
      total_usd: sum((t) => t.total_usd),
      ceiling_usd: sum((t) => t.ceiling_usd),
    },
    summary,
    estimate: true,
    prices: [
      {
        key: 'ci_usd_per_minute',
        label: 'CI minutes',
        unit: 'USD per build minute',
        value: 0.008,
        default: 0.008,
        estimate: true,
        changed: false,
        source: 'ADR-004: a GitHub Actions Linux minute beyond the free quota.',
        note: null,
      },
    ],
    ...overrides,
  }
}

describe('API contract', () => {
  it('the spend paths are in the OpenAPI document', () => {
    expectTypeOf<paths>().toHaveProperty('/api/spend/events/{event_id}')
    expectTypeOf<paths>().toHaveProperty('/api/spend/prices')
    expectTypeOf<paths>().toHaveProperty('/api/spend/prices/{key}')
  })
})

describe('money', () => {
  it('rounds costs up and budgets down to the cent', () => {
    expect(money(7.62875)).toBe('$7.63')
    expect(money(12.5)).toBe('$12.50')
    expect(money(1234.5)).toBe('$1,234.50')
    expect(budget(49.202953)).toBe('$49.20')
    expect(budget(39.6784)).toBe('$39.67')
    expect(days(454)).toBe('19 days')
    expect(days(5)).toBe('1 day')
    expect(hours(46)).toBe('46 hours')
    expect(hours(5.5)).toBe('5.5 hours')
    expect(hours(1)).toBe('1 hour')
  })
})

function renderAt(path: string, api: Record<string, () => Reply> = {}) {
  const mock = stubApi(manager, api)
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

function setValue(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(new RegExp(`^${label}`)), { target: { value } })
}

describe('event setup (COST-01)', () => {
  it('saving a cap below the fixed costs shows why next to the spend cap', async () => {
    const why =
      "Each team's fixed costs come to about $10.33 from set-up to teardown (hosting $5.06, " +
      'database $3.60, CI $1.68), which is more than the $1 spend cap. Raise the cap to at least ' +
      '$3, or make AI access shorter.'
    renderAt('/events/new', {
      'POST /api/events': () => ({
        status: 422,
        body: {
          detail: {
            code: 'invalid_event',
            message: '1 field needs attention.',
            fields: { spend_cap_usd: why },
          },
        },
      }),
    })
    await screen.findByLabelText(/^Event name/)
    setValue('Event name', 'Weekend Build Beirut')
    setValue('Starts', '2030-03-09T10:00')
    setValue('Building starts', '2030-03-09T11:00')
    setValue('Ends', '2030-03-11T10:00')
    setValue('AI access opens', '2030-03-09T10:00')
    setValue('AI access closes', '2030-03-11T08:00')
    setValue('Spend cap per team', '1')
    await userEvent.click(screen.getByRole('button', { name: 'Create event' }))
    expect((await screen.findAllByText(/1 field needs attention/))[0]).toBeVisible()
    expect(screen.getByLabelText(/^Spend cap per team/)).toHaveAccessibleDescription(
      new RegExp(`what is left is its AI budget.*${why.replace(/[$().]/g, '\\$&')}`),
    )
  })

  it('the event page shows the fixed costs and the AI budget they leave', async () => {
    const { container } = renderAt(`/events/${EVENT_ID}?tab=budget`, {
      [`GET /api/events/${EVENT_ID}`]: () => ({ body: makeEvent() }),
      [`GET /api/events/${EVENT_ID}/teams`]: () => ({
        body: { event_id: EVENT_ID, approved: 0, pending: 0, max_teams: 10, teams: [] },
      }),
    })
    const heading = await screen.findByRole('heading', { name: 'Spend per team' })
    const section = heading.closest('section')
    if (!section) throw new Error('no spend section')
    expect(within(section).getByText('Estimate')).toBeVisible()
    expect(
      within(section).getByText(
        /hosting \(about 19 days, from set-up until its app is removed\), its database \(about 35 days\) and its builds while AI access is open \(46 hours\)/,
      ),
    ).toBeVisible()
    expect(within(section).getByText('$5.06')).toBeVisible() // hosting, rounded up
    expect(within(section).getByText('$1.68')).toBeVisible()
    expect(within(section).getByText('$10.33')).toBeVisible()
    expect(within(section).getByTestId('ai-budget')).toHaveTextContent('$39.67 of the $50 cap')
    expect(within(section).queryByTestId('prices-frozen')).toBeNull()
    expect(within(section).queryByText('Design searches')).toBeNull()
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('warns when a price rise means the cap no longer covers the fixed costs', async () => {
    renderAt(`/events/${EVENT_ID}?tab=budget`, {
      [`GET /api/events/${EVENT_ID}`]: () => ({
        body: makeEvent({
          spend: {
            ...summary,
            fixed_per_team: { ...summary.fixed_per_team, ci_usd: 180, total_usd: 180.7 },
            ai_budget_per_team_usd: 0,
            minimum_cap_usd: 182,
            within_cap: false,
            prices_frozen: true,
            estimate: false,
          },
        }),
      }),
      [`GET /api/events/${EVENT_ID}/teams`]: () => ({
        body: { event_id: EVENT_ID, approved: 0, pending: 0, max_teams: 10, teams: [] },
      }),
    })
    expect(
      await screen.findByText("The spend cap no longer covers each team's fixed costs."),
    ).toBeVisible()
    expect(screen.getByText(/less than the \$\s*1 minimum AI budget left/)).toBeVisible()
    expect(screen.getByText(/Raise the spend cap to at least \$\s*182/)).toBeVisible()
    expect(screen.getByTestId('prices-frozen')).toHaveTextContent(
      'AI access has opened, so this event keeps the prices it opened with.',
    )
    expect(screen.queryByText('Estimate')).toBeNull()
  })
})

function renderConsole(routes: Record<string, () => Reply>) {
  stubApi(manager, {
    'GET /api/events': () => ({ body: [makeEvent({ status: 'open' })] }),
    ...routes,
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <main>
        <Console panels={[panel]} />
      </main>
    </QueryClientProvider>,
  )
}

describe('console spend panel (COST-03)', () => {
  it('is registered on the console', () => {
    expect(consolePanels.map((p) => p.id)).toContain('spend')
  })

  it('shows each team and the event total: AI actual, the rest estimated', async () => {
    const { container } = renderConsole({
      [`GET /api/spend/events/${EVENT_ID}`]: () => ({
        body: makeSpend([
          team(),
          team({
            team_id: 'team-2',
            team_name: 'Harbour',
            ai_usd: 0,
            total_usd: 10.3216,
          }),
        ]),
      }),
    })
    const table = await screen.findByRole('table', { name: /What each approved team costs/ })
    const rows = within(table).getAllByRole('row')
    expect(rows).toHaveLength(4) // header, two teams, total
    const [, lamplight, harbour, total] = rows
    if (!lamplight || !harbour || !total) throw new Error('rows missing')
    expect(within(lamplight).getByRole('rowheader')).toHaveTextContent('Lamplight')
    expect(within(lamplight).getByText('$12.50')).toBeVisible()
    expect(within(lamplight).getByText('of $39.67')).toBeVisible()
    expect(within(lamplight).getByText('—')).toBeVisible() // design, until E10
    expect(within(lamplight).getByText('$22.83')).toBeVisible()
    expect(within(harbour).getByRole('rowheader')).toHaveTextContent('Harbour')
    expect(within(total).getByRole('rowheader')).toHaveTextContent('Event total')
    expect(within(total).getByText('$3.36')).toBeVisible() // CI for both teams
    expect(within(total).getByText('$33.15')).toBeVisible()
    expect(
      within(table).getByRole('columnheader', { name: 'Most it can cost (setup to teardown)' }),
    ).toBeVisible()
    expect(screen.getByText(/the event costs at most \$500/)).toBeVisible()
    expect(
      screen.getByText(/46 hours of AI access, hosting kept about 19 days\) are about \$10.33/),
    ).toBeVisible()
    expect(screen.getAllByText('Estimate').length).toBeGreaterThan(0)
    expect(screen.getByText('Prices used')).toBeVisible()
    expect(await axe(container)).toHaveNoViolations()
  })

  it('flags a team that could cost more than the cap', async () => {
    renderConsole({
      [`GET /api/spend/events/${EVENT_ID}`]: () => ({
        body: makeSpend([team({ over_cap: true, ceiling_usd: 52.15, database_limit_mb: 102400 })]),
      }),
    })
    expect(await screen.findByText('Lamplight could cost more than the spend cap.')).toBeVisible()
    expect(screen.getByText('Over the cap')).toBeVisible()
  })

  it('says when there are no approved teams yet', async () => {
    renderConsole({ [`GET /api/spend/events/${EVENT_ID}`]: () => ({ body: makeSpend([]) }) })
    expect(await screen.findByRole('heading', { name: 'No approved teams yet' })).toBeVisible()
  })

  it('explains a refusal in plain words', async () => {
    renderConsole({ [`GET /api/spend/events/${EVENT_ID}`]: () => problem(403, 'forbidden') })
    expect(
      await screen.findByText('Only the managers of this event can see what it costs.'),
    ).toBeVisible()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeVisible()
  })
})
