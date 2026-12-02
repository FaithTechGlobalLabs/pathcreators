import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { applyRouteGuards } from '../../../app/auth/guards'
import { signedIn, stubApi, type Reply } from '../../../app/auth/testing'
import { axePage } from '../../../test/axe'
import type { Team } from '../../teams/api'
import { makeInvites, memberView } from '../../teams/testing'
import { routes } from '../routes'
import type { TeamAIUsage } from './ai-budget'

afterEach(() => {
  vi.unstubAllGlobals()
})

function makeUsage(overrides: Partial<TeamAIUsage> = {}): TeamAIUsage {
  return {
    team_id: 'team-1',
    team_name: 'Lamplight',
    event_id: 'ev-1',
    status: 'ok',
    percent_used: 32,
    limiting: 'budget',
    budget_percent_used: 32,
    used_usd: 12.8,
    budget_usd: 40,
    spend_cap_usd: 50,
    tokens_used: 123456,
    tokens_limit: 2000000,
    requests_used: 120,
    requests_limit: 2000,
    rate_per_minute: 120,
    max_concurrent: 24,
    last_used_at: '2030-03-10T18:00:00Z',
    message: 'Your team has used 32% of its AI budget.',
    ...overrides,
  }
}

function renderTeam(team: Team, usage: () => Reply) {
  const mock = stubApi(signedIn({ id: team.my_user_id }), {
    'GET /api/teams/team-1': () => ({ body: team }),
    'GET /api/teams/team-1/invites': () => ({ body: makeInvites() }),
    'GET /api/ai-usage/teams/team-1': usage,
  })
  const router = createMemoryRouter(applyRouteGuards(routes, []), {
    initialEntries: ['/teams/team-1?tab=build'],
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <main>
        <RouterProvider router={router} />
      </main>
    </QueryClientProvider>,
  )
  return { ...view, mock }
}

async function budgetSection() {
  const heading = await screen.findByRole('heading', { name: 'AI budget' })
  const section = heading.closest('section')
  if (!section) throw new Error('no section')
  return within(section)
}

const approved = memberView({ status: 'approved', decided_at: '2030-01-05T10:00:00Z' })

describe('AI budget section (E06.S3, GW-09)', () => {
  it('shows the share of the budget used as a labelled bar, with the details', async () => {
    const { container } = renderTeam(approved, () => ({ body: makeUsage() }))
    const section = await budgetSection()
    expect(await section.findByText('32% of your AI budget used')).toBeInTheDocument()
    // Three meters, one per limit, each with its value in words.
    const limits = within(section.getByRole('list', { name: "Your team's AI limits" }))
    expect(limits.getAllByRole('meter')).toHaveLength(3)
    expect(limits.getByRole('meter', { name: /Spend/ })).toHaveAttribute(
      'aria-valuetext',
      '$12.80 of $40.00 (32%). OK',
    )
    expect(limits.getByRole('meter', { name: /Requests/ })).toHaveAttribute(
      'aria-valuetext',
      '120 of 2,000 (6%). OK',
    )
    expect(limits.getByRole('meter', { name: /Tokens/ })).toHaveAttribute(
      'aria-valuetext',
      '123,456 of 2,000,000 (6%). OK',
    )
    // The limit the team reaches first is named, so 32% never contradicts the numbers.
    expect(limits.getByRole('meter', { name: /Spend.*Closest limit/ })).toBeInTheDocument()
    expect(
      section.getByText(/That's your spend, the limit your team will reach first/),
    ).toBeVisible()
    expect(section.getByText('Your team has used 32% of its AI budget.')).toBeInTheDocument()
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('warns from 80%', async () => {
    renderTeam(approved, () => ({
      body: makeUsage({ status: 'near_limit', percent_used: 85, message: 'Use it wisely.' }),
    }))
    const section = await budgetSection()
    expect(await section.findByText('Your team is close to its AI budget.')).toBeInTheDocument()
    expect(section.getByText('Use it wisely.')).toBeInTheDocument()
  })

  it('says AI is paused at 100%', async () => {
    const reached = makeUsage({
      status: 'reached',
      percent_used: 100,
      budget_percent_used: 100,
      message: 'Your team has used all of its AI budget, so AI is paused.',
    })
    const { container } = renderTeam(approved, () => ({ body: reached }))
    const section = await budgetSection()
    expect(await section.findByText('AI is paused for your team.')).toBeInTheDocument()
    expect(section.getByText('Your code is safe in your team repo.')).toBeInTheDocument()
    expect(section.getByRole('meter', { name: /Spend/ })).toHaveAttribute(
      'aria-valuetext',
      expect.stringMatching(/Limit reached/) as string,
    )
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('explains a budget that is not set up yet', async () => {
    renderTeam(approved, () => ({
      body: makeUsage({ status: 'not_set_up', message: 'Being set up.', percent_used: 0 }),
    }))
    const section = await budgetSection()
    expect(await section.findByText('Being set up.')).toBeInTheDocument()
    expect(section.queryByRole('meter')).not.toBeInTheDocument()
  })

  it('offers to try again when the budget cannot be loaded', async () => {
    renderTeam(approved, () => ({ status: 503, body: { detail: { code: 'x', message: 'down' } } }))
    const section = await budgetSection()
    expect(
      await section.findByRole('button', { name: 'Try again' }, { timeout: 5000 }),
    ).toBeInTheDocument()
  })

  it('is hidden until the team is approved', async () => {
    const pending = memberView({ status: 'pending' })
    renderTeam(pending, () => ({ body: makeUsage() }))
    await screen.findByRole('heading', { name: 'Lamplight' })
    expect(screen.queryByRole('heading', { name: 'AI budget' })).not.toBeInTheDocument()
  })
})
