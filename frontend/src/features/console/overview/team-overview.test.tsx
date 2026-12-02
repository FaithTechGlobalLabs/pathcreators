import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import openapi from '../../../api/generated/openapi.json'
import type { Reply } from '../../../app/auth/testing'
import { axe } from '../../../test/axe'
import { consolePanels } from '../registry'
import { renderConsolePanels } from '../testing'
import {
  applySort,
  ATTENTION_ORDER,
  DEFAULT_SORT,
  type Attention,
  type EventOverview,
  type Stage,
  type TeamOverview,
} from './_team-overview-api'
import { AttentionChips, OverviewView } from './_team-overview-view'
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
  return renderConsolePanels([panel], {
    'GET /api/events': () => ({ body: [event()] }),
    ...routes,
  })
}

async function table() {
  return screen.findByRole('table', { name: 'Teams' })
}

function teamRows(t: HTMLElement) {
  // The header row has no row header (th scope=row); every team row has one.
  return within(t)
    .getAllByRole('row')
    .filter((r) => within(r).queryAllByRole('rowheader').length > 0)
}

function names(t: HTMLElement) {
  return teamRows(t).map((r) => within(r).getByRole('rowheader').textContent)
}

describe('the console section "Teams" (C-02, C-04, C-05)', () => {
  it('is registered through the console registry', () => {
    expect(panel).toMatchObject({ id: 'team-overview', section: 'teams' })
    expect(consolePanels.map((p) => p.id)).toContain('team-overview')
  })

  it('demo: 50 teams load in a lean table, then filter to the ones that need attention', async () => {
    const user = userEvent.setup()
    const started = performance.now()
    const { container } = renderConsole({ [overviewUrl]: () => ({ body: overview() }) })
    const grid = await table()
    expect(teamRows(grid)).toHaveLength(50)
    expect(performance.now() - started).toBeLessThan(3000)
    expect(screen.getByText(/10 of 50 teams need attention\./)).toBeVisible()

    // Seven columns, then the "⋯" menu (C-04): the rest is in the team's drawer.
    const headers = within(grid)
      .getAllByRole('columnheader')
      .map((h) => h.textContent)
    expect(headers).toEqual([
      'Team',
      'Status',
      'Members',
      'Intake',
      'Deploy',
      'AI usage',
      'Needs attention',
      'Actions',
    ])

    await user.click(screen.getByRole('radio', { name: 'Needs attention 10' }))
    expect(teamRows(grid)).toHaveLength(10)
    expect(screen.getByText('Showing 10 of 50 teams.')).toBeVisible()
    for (const row of teamRows(grid)) {
      expect(within(row).getByRole('list', { name: /needs attention/ })).toBeVisible()
    }
    const failed = within(grid).getByRole('row', { name: /Lamplight 01/ })
    expect(
      within(failed).getByText('Setup failed', { selector: '[data-slot=live-status]' }),
    ).toBeVisible()
    // Two reasons as chips, the rest as "+N" (read out in full).
    expect(within(failed).getByText('+1')).toBeVisible()

    expect((await axe(container)).violations).toEqual([])
  })

  it('searches by name and filters by status', async () => {
    const user = userEvent.setup()
    renderConsole({ [overviewUrl]: () => ({ body: overview() }) })
    const grid = await table()

    await user.type(screen.getByRole('searchbox', { name: 'Search teams' }), 'beacon')
    expect(names(grid)).toEqual(expect.arrayContaining([expect.stringMatching(/^Beacon 02/)]))
    expect(teamRows(grid).every((r) => /Beacon/.test(r.textContent))).toBe(true)
    expect(screen.getByRole('list', { name: 'Filters' })).toHaveTextContent('beacon')

    await user.clear(screen.getByRole('searchbox', { name: 'Search teams' }))
    await user.click(screen.getByRole('button', { name: 'All statuses' }))
    await user.click(await screen.findByRole('menuitemradio', { name: 'Waiting for approval (1)' }))
    expect(teamRows(grid)).toHaveLength(1)
    expect(within(grid).getByRole('rowheader')).toHaveTextContent('Compass 16')

    await user.type(screen.getByRole('searchbox', { name: 'Search teams' }), 'nobody')
    expect(screen.getByRole('heading', { name: 'No team matches these filters' })).toBeVisible()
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
    expect(header('AI usage')).toHaveAttribute('aria-sort', 'ascending')
    expect(header('Needs attention')).not.toHaveAttribute('aria-sort')
    await user.click(within(header('AI usage')).getByRole('button'))
    expect(header('AI usage')).toHaveAttribute('aria-sort', 'descending')
    expect(names(grid)[0]).toBe('Harbour 11')

    await user.click(within(header('Team')).getByRole('button'))
    expect(header('Team')).toHaveAttribute('aria-sort', 'ascending')
    const shown = names(grid)
    expect(shown).toEqual([...shown].sort((a, b) => a.localeCompare(b)))
  })

  it('opens a team in a side drawer, with what needs attention first and ‹ › to the next', async () => {
    const user = userEvent.setup()
    renderConsole({ [overviewUrl]: () => ({ body: overview() }) })
    const grid = await table()
    await user.click(within(grid).getByRole('button', { name: 'Lamplight 01' }))
    const drawer = await screen.findByRole('dialog', { name: 'Lamplight 01' })
    expect(within(drawer).getByRole('link', { name: 'Team page' })).toHaveAttribute(
      'href',
      '/teams/00000000-0000-4000-8000-000000000000',
    )
    for (const tab of ['Overview', 'Members', 'Quota', 'Repo and deploy', 'Activity']) {
      expect(within(drawer).getByRole('tab', { name: tab })).toBeInTheDocument()
    }
    // Each reason comes with its fix.
    expect(
      within(drawer).getAllByRole('button', { name: 'Retry setup for Lamplight 01' }),
    ).not.toHaveLength(0)
    expect(
      within(drawer).getByRole('button', { name: 'Create repository for Lamplight 01' }),
    ).toBeVisible()

    await user.click(within(drawer).getByRole('button', { name: /^Next team: / }))
    expect(await screen.findByRole('dialog', { name: /Mustard 06|Harbour 11/ })).toBeVisible()
  })

  it('opens the drawer from the address (?team=), and the row "⋯" has the actions that fit', async () => {
    const user = userEvent.setup()
    renderConsolePanels(
      [panel],
      {
        'GET /api/events': () => ({ body: [event()] }),
        [overviewUrl]: () => ({ body: overview() }),
      },
      { path: '/console/teams?team=00000000-0000-4000-8000-000000000015' },
    )
    expect(await screen.findByRole('dialog', { name: 'Compass 16' })).toBeVisible()
    await user.keyboard('{Escape}')
    await user.click(await screen.findByRole('button', { name: 'Actions for Compass 16' }))
    const menu = await screen.findByRole('menu')
    expect(within(menu).getByRole('menuitem', { name: 'Approve…' })).toBeVisible()
    expect(within(menu).getByRole('menuitem', { name: 'Reject…' })).toBeVisible()
  })

  it('sorts design usage with unmeasured teams last', () => {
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
    const client = new QueryClient()
    const { rerender } = render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <OverviewView overview={before} />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    await user.click(screen.getByRole('button', { name: 'All statuses' }))
    await user.click(await screen.findByRole('menuitemradio', { name: 'Waiting for approval (1)' }))

    const after = overview([team(0), team(1)])
    rerender(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <OverviewView overview={after} />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(screen.getByRole('heading', { name: 'No team matches these filters' })).toBeVisible()
    await user.click(screen.getByRole('button', { name: /^Status: Waiting for approval/ }))
    expect(
      await screen.findByRole('menuitemradio', { name: 'Waiting for approval (0)' }),
    ).toHaveAttribute('aria-checked', 'true')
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

describe('rejected teams in Needs attention (#39)', () => {
  it('are not "On track": they are not taking part', () => {
    render(<AttentionChips team={team(1, { stage: 'rejected', team_status: 'rejected' })} />)
    expect(screen.getByText('Not taking part')).toBeVisible()
    expect(screen.queryByText('On track')).toBeNull()
  })

  it('a team taking part with nothing wrong is on track', () => {
    render(<AttentionChips team={team(2)} />)
    expect(screen.getByText('On track')).toBeVisible()
  })
})
