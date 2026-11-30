import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import openapi from '../../../api/generated/openapi.json'
import { signedIn, stubApi, type Reply } from '../../../app/auth/testing'
import { axe } from '../../../test/axe'
import { Console } from '../Console'
import { consolePanels } from '../registry'
import {
  applySort,
  ATTENTION_ORDER,
  DEFAULT_SORT,
  type Attention,
  type EventOverview,
  type Stage,
  type TeamOverview,
} from './_team-overview-api'
import { OverviewView } from './_team-overview-view'
import { panel } from './team-overview'

afterEach(() => {
  vi.unstubAllGlobals()
})

const EVENT = '11111111-1111-4111-8111-111111111111'
const NOW = '2030-03-10T17:00:00Z'

function event() {
  return {
    id: EVENT,
    name: 'Build Night Beirut',
    status: 'open',
    timezone: 'Asia/Beirut',
    starts_at: '2030-03-10T16:00:00Z',
    ends_at: '2030-03-10T23:00:00Z',
  }
}

const WORDS = ['Lamplight', 'Beacon', 'Harbour', 'Cedar', 'Olive', 'Mustard', 'Ember', 'Compass']

/** One healthy, active team; `overrides` plants a problem. */
function team(i: number, overrides: Partial<TeamOverview> = {}): TeamOverview {
  const id = `00000000-0000-4000-8000-${String(i).padStart(12, '0')}`
  return {
    team_id: id,
    team_name: `${WORDS[i % WORDS.length] ?? 'Team'} ${String(i + 1).padStart(2, '0')}`,
    team_status: 'approved',
    stage: 'active',
    needs_attention: false,
    attention: [],
    members: { total: 6, builders: 4, participants: 2 },
    intake: { complete: 6, total: 6 },
    usernames: { verified: 4, unverified: 0, missing: 0 },
    provisioning: {
      state: 'active',
      parts: ['namespace', 'database', 'repository', 'web_address'].map((part) => ({
        part,
        state: 'succeeded' as const,
      })),
      last_error: null,
    },
    repo: {
      created: true,
      requested: true,
      url: `https://github.com/faithtech/team-${String(i)}`,
      problem: false,
    },
    invites: { invited: 4, accepted: 4, pending: 0, pending_over_24h: 0, failed: 0 },
    onboarding: { onboarded: 4, builders: 4 },
    ai: {
      status: 'ok',
      percent_used: 10 + (i % 5) * 10,
      limiting: 'budget',
      used_usd: 5 + (i % 5) * 5,
      budget_usd: 50,
      spend_cap_usd: 50,
    },
    design: null,
    last_deploy: {
      status: 'succeeded',
      started_at: '2030-03-10T16:37:00Z',
      finished_at: '2030-03-10T16:40:00Z',
      log_url: `https://github.com/faithtech/team-${String(i)}/actions/runs/1`,
    },
    deployed_ok: true,
    help: { open: 0, in_progress: 0, oldest_at: null },
    database: { state: 'ok', bytes: 40 * 1024 * 1024, limit_mb: 1024 },
    ...overrides,
  }
}

function flagged(i: number, attention: Attention[], overrides: Partial<TeamOverview> = {}) {
  return team(i, { needs_attention: true, attention, ...overrides })
}

/** 50 teams; every fifth one has a problem (10 need attention), some with specific ones. */
function fiftyTeams(): TeamOverview[] {
  return Array.from({ length: 50 }, (_, i) => {
    if (i === 0) {
      return flagged(0, ['provisioning_failed', 'no_repo', 'no_deploy'], {
        stage: 'failed',
        provisioning: {
          state: 'failed',
          parts: [
            { part: 'namespace', state: 'succeeded' },
            { part: 'database', state: 'failed' },
          ],
          last_error: 'We couldn’t create the team database.',
        },
        repo: { created: false, requested: false, url: null, problem: false },
        last_deploy: null,
        deployed_ok: false,
      })
    }
    if (i === 5) {
      return flagged(5, ['help_open'], { help: { open: 1, in_progress: 1, oldest_at: NOW } })
    }
    if (i === 10) {
      return flagged(10, ['budget_high'], {
        ai: { ...team(10).ai, status: 'near_limit', percent_used: 92, used_usd: 46 },
      })
    }
    if (i === 15) {
      return flagged(15, ['awaiting_approval', 'usernames_missing'], {
        team_status: 'pending',
        stage: 'awaiting_approval',
        usernames: { verified: 2, unverified: 1, missing: 1 },
        ai: { ...team(15).ai, status: 'not_set_up', percent_used: 0, used_usd: 0, budget_usd: 0 },
        provisioning: { state: null, parts: [], last_error: null },
        database: null,
        last_deploy: null,
        deployed_ok: false,
        repo: { created: false, requested: false, url: null, problem: false },
        invites: { invited: 0, accepted: 0, pending: 0, pending_over_24h: 0, failed: 0 },
        onboarding: { onboarded: 0, builders: 4 },
      })
    }
    if (i % 5 === 0) {
      return flagged(i, ['invites_pending'], {
        invites: { invited: 4, accepted: 3, pending: 1, pending_over_24h: 1, failed: 0 },
      })
    }
    return team(i)
  })
}

function overview(teams: TeamOverview[] = fiftyTeams()): EventOverview {
  const byStage = Object.fromEntries(
    [
      'awaiting_approval',
      'rejected',
      'setting_up',
      'failed',
      'awaiting_repo',
      'ready',
      'active',
      'closed',
      'removing',
    ].map((s) => [s, teams.filter((t) => t.stage === (s as Stage)).length]),
  ) as Record<Stage, number>
  return {
    event_id: EVENT,
    event_name: 'Build Night Beirut',
    event_timezone: 'Asia/Beirut',
    window_opens_at: '2030-03-10T16:00:00Z',
    window_closes_at: '2030-03-10T22:00:00Z',
    window_open: true,
    generated_at: NOW,
    counts: {
      teams: teams.length,
      needs_attention: teams.filter((t) => t.needs_attention).length,
      by_stage: byStage,
    },
    teams: [...teams].sort((a, b) => Number(b.needs_attention) - Number(a.needs_attention)),
  }
}

const overviewUrl = `GET /api/console-overview/events/${EVENT}`

function renderConsole(routes: Record<string, () => Reply>) {
  const mock = stubApi(signedIn({ roles: ['event-manager'] }), {
    'GET /api/events': () => ({ body: [event()] }),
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

async function table() {
  return screen.findByRole('table', { name: 'Readiness and usage' })
}

function teamRows(t: HTMLElement) {
  // The header row has no row header (th scope=row); every team row has one.
  return within(t)
    .getAllByRole('row')
    .filter((r) => within(r).queryAllByRole('rowheader').length > 0)
}

describe('the console overview: teams at a glance', () => {
  it('is the first console section, registered through the console registry', () => {
    expect(panel).toMatchObject({ id: 'team-overview', area: 'overview', order: 0 })
    const overviewIds = consolePanels.filter((p) => p.area === 'overview').map((p) => p.id)
    expect(overviewIds.slice(0, 2)).toEqual(['team-overview', 'intake-summary'])
  })

  it('demo: 50 teams load, then filter to the ones that need attention', async () => {
    const user = userEvent.setup()
    const started = performance.now()
    const { container } = renderConsole({ [overviewUrl]: () => ({ body: overview() }) })
    const grid = await table()
    expect(teamRows(grid)).toHaveLength(50)
    expect(performance.now() - started).toBeLessThan(3000)
    expect(screen.getByText(/10 of 50 teams need attention\./)).toBeVisible()

    // Every OPS-01 column is there.
    const headers = within(grid)
      .getAllByRole('columnheader')
      .map((h) => h.textContent)
    expect(headers).toEqual([
      'Team',
      'Actions',
      'Needs attention',
      'Members',
      'Intake',
      'GitHub usernames',
      'Setup',
      'Repository',
      'Invites',
      'Builders signed in',
      'AI usage',
      'Design usage',
      'Last deploy',
      'Spend',
      'Help requests',
      'Database',
    ])

    await user.click(
      screen.getByRole('checkbox', { name: /Only teams that need attention \(10\)/ }),
    )
    expect(teamRows(grid)).toHaveLength(10)
    expect(screen.getByRole('status')).toHaveTextContent('Showing 10 of 50 teams.')
    for (const row of teamRows(grid)) {
      expect(within(row).getByRole('list', { name: /needs attention/ })).toBeVisible()
    }
    const failed = within(grid).getByRole('row', { name: /Lamplight 01/ })
    expect(
      within(failed).getByRole('link', { name: /^Setup failed for Lamplight 01/ }),
    ).toBeVisible()
    expect(within(failed).getByText('Stuck: database')).toBeVisible()

    expect((await axe(container)).violations).toEqual([])
  })

  it('searches by name and filters by status', async () => {
    const user = userEvent.setup()
    renderConsole({ [overviewUrl]: () => ({ body: overview() }) })
    const grid = await table()

    await user.type(screen.getByRole('searchbox', { name: 'Search teams' }), 'beacon')
    expect(teamRows(grid).map((r) => within(r).getByRole('rowheader').textContent)).toEqual(
      expect.arrayContaining([expect.stringMatching(/^Beacon 02/)]),
    )
    expect(teamRows(grid).every((r) => /Beacon/.test(r.textContent))).toBe(true)

    await user.clear(screen.getByRole('searchbox', { name: 'Search teams' }))
    await user.selectOptions(screen.getByRole('combobox', { name: 'Status' }), 'awaiting_approval')
    expect(teamRows(grid)).toHaveLength(1)
    expect(within(grid).getByRole('rowheader')).toHaveTextContent('Compass 16')

    await user.type(screen.getByRole('searchbox', { name: 'Search teams' }), 'nobody')
    expect(screen.getByText('No team matches these filters.')).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Show every team' }))
    expect(teamRows(await table())).toHaveLength(50)
  })

  it('sorts by any column, telling assistive technology which way', async () => {
    const user = userEvent.setup()
    renderConsole({ [overviewUrl]: () => ({ body: overview() }) })
    const grid = await table()
    const header = (name: string) =>
      within(grid).getByRole('columnheader', { name: new RegExp(`^${name}`) })
    expect(header('Needs attention')).toHaveAttribute('aria-sort', 'descending')

    await user.click(within(header('AI usage')).getByRole('button'))
    expect(header('AI usage')).toHaveAttribute('aria-sort', 'descending')
    expect(header('Needs attention')).toHaveAttribute('aria-sort', 'none')
    expect(within(teamRows(grid)[0] as HTMLElement).getByRole('rowheader')).toHaveTextContent(
      'Harbour 11',
    )

    await user.click(within(header('AI usage')).getByRole('button'))
    expect(header('AI usage')).toHaveAttribute('aria-sort', 'ascending')

    await user.click(within(header('Team')).getByRole('button'))
    expect(header('Team')).toHaveAttribute('aria-sort', 'ascending')
    const names = teamRows(grid).map(
      (r) => within(within(r).getByRole('rowheader')).getByRole('link').textContent,
    )
    expect(names).toEqual([...names].sort((a, b) => a.localeCompare(b)))
  })

  it('links each team to its page and each problem to the panel that fixes it', async () => {
    renderConsole({ [overviewUrl]: () => ({ body: overview() }) })
    const grid = await table()
    const lamplight = within(grid).getByRole('row', { name: /Lamplight 01/ })
    expect(within(lamplight).getByRole('link', { name: 'Lamplight 01' })).toHaveAttribute(
      'href',
      '/teams/00000000-0000-4000-8000-000000000000',
    )
    expect(
      within(lamplight).getByRole('link', { name: /Setup failed for Lamplight 01/ }),
    ).toHaveAttribute('href', '#panel-team-environments')

    const helped = within(grid).getByRole('row', { name: /Mustard 06/ })
    expect(within(helped).getByRole('link', { name: /1 open, 1 in progress/ })).toHaveAttribute(
      'href',
      '#panel-help-inbox',
    )
    const pending = within(grid).getByRole('row', { name: /Compass 16/ })
    expect(
      within(pending).getByRole('link', { name: /1 missing, 1 not confirmed/ }),
    ).toHaveAttribute('href', '#panel-intake-summary')
    // No design gateway has registered a provider yet: nothing to measure.
    expect(within(pending).getAllByText('Not measured')).toHaveLength(1)
    expect(within(pending).getByText('Not set up')).toBeVisible()

    const healthy = within(grid).getByRole('row', { name: /Beacon 02/ })
    expect(within(healthy).getByText('On track')).toBeVisible()
    expect(within(healthy).getByText('$10.00')).toBeVisible()
    expect(within(healthy).getByText('20 min ago')).toBeVisible()
    expect(within(healthy).getByText('40 MB')).toBeVisible()
  })

  it('shows design usage once the design gateway measures it, and sorts by it', () => {
    const design = (status: 'ok' | 'reached' | 'not_set_up', percent_used: number) => ({
      ...team(0).ai,
      status,
      percent_used,
    })
    const teams = [
      team(1, { design: design('ok', 40) }),
      team(2, { design: design('reached', 100) }),
      team(3, { design: design('not_set_up', 0) }),
      team(4),
    ]
    render(
      <MemoryRouter>
        <OverviewView overview={overview(teams)} />
      </MemoryRouter>,
    )
    const row = (name: RegExp) => screen.getByRole('row', { name })
    expect(within(row(/Beacon 02/)).getByText('of searches')).toBeVisible()
    expect(
      within(row(/Beacon 02/)).getByRole('progressbar', { name: 'Beacon 02 design usage: 40%' }),
    ).toBeVisible()
    expect(within(row(/Harbour 03/)).getByText('searches paused')).toBeVisible()
    expect(within(row(/Cedar 04/)).getAllByText('Not set up')).toHaveLength(1)
    expect(within(row(/Olive 05/)).getByText('Not measured')).toBeInTheDocument()

    // Unmeasured and not-set-up teams sort below every measured one.
    const order = applySort(teams, { key: 'design', direction: 'descending' }).map(
      (t) => t.team_name,
    )
    expect(order.slice(0, 2)).toEqual(['Harbour 03', 'Beacon 02'])
  })

  it('ranks reasons in the same order as the API', () => {
    expect(ATTENTION_ORDER).toEqual(openapi.components.schemas.Attention.enum)
  })

  it('sorts most urgent first by default, exactly as the API orders teams', () => {
    // The API's order: by the most urgent reason, then more reasons, then by name.
    const apiOrder = [
      flagged(1, ['provisioning_failed', 'no_deploy']),
      flagged(2, ['provisioning_failed']),
      flagged(3, ['budget_high']),
      flagged(4, ['help_open', 'no_repo']),
      flagged(5, ['help_open']),
      flagged(6, ['no_repo', 'builders_not_onboarded', 'no_deploy', 'deploy_failed']),
      flagged(7, ['deploy_failed']),
      team(9), // Beacon 10 and Lamplight 09 are on track: by name
      team(8),
    ]
    const shuffled = [...apiOrder].reverse()
    expect(applySort(shuffled, DEFAULT_SORT).map((t) => t.team_name)).toEqual(
      apiOrder.map((t) => t.team_name),
    )
  })

  it('keeps the chosen status in the list when its last team moves on', async () => {
    const user = userEvent.setup()
    const before = overview([
      team(0),
      flagged(1, ['awaiting_approval'], { stage: 'awaiting_approval' }),
    ])
    const { rerender } = render(
      <MemoryRouter>
        <OverviewView overview={before} />
      </MemoryRouter>,
    )
    const status = screen.getByRole('combobox', { name: 'Status' })
    await user.selectOptions(status, 'awaiting_approval')

    const after = overview([team(0), team(1)])
    rerender(
      <MemoryRouter>
        <OverviewView overview={after} />
      </MemoryRouter>,
    )
    expect(status).toHaveValue('awaiting_approval')
    expect(within(status).getByRole('option', { name: 'Waiting for approval (0)' })).toBeVisible()
    expect(screen.getByText('No team matches these filters.')).toBeVisible()
  })

  it('explains a refusal and an event with no teams', async () => {
    const { unmount } = renderConsole({
      [overviewUrl]: () => ({ status: 403, body: { detail: { code: 'forbidden', message: 'x' } } }),
    })
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Only this event's managers can see its teams.",
    )
    expect(screen.getByRole('button', { name: 'Try again' })).toBeVisible()
    unmount()

    const { container } = renderConsole({ [overviewUrl]: () => ({ body: overview([]) }) })
    expect(await screen.findByRole('heading', { name: 'No teams yet' })).toBeVisible()
    expect((await axe(container)).violations).toEqual([])
  })
})
