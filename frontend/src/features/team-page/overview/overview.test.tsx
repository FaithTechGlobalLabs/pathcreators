import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { applyRouteGuards } from '../../../app/auth/guards'
import { signedIn, stubApi, type Reply } from '../../../app/auth/testing'
import { axePage } from '../../../test/axe'
import type { Team } from '../../teams/api'
import { DANIEL, makeTeam } from '../../teams/testing'
import { routes } from '../routes'

afterEach(() => {
  vi.unstubAllGlobals()
})

const builder: Team = makeTeam({
  status: 'approved',
  my_user_id: DANIEL.user_id,
  my_role: 'member',
  permissions: { manage: false, edit_own_flag: true, leave: true, changes_open: true },
  // On now (the one phase rule reads the times, not the API's status).
  event: {
    ...makeTeam().event,
    starts_at: '2020-03-10T16:00:00Z',
    ends_at: '2099-03-10T22:00:00Z',
    window_opens_at: '2020-03-10T16:00:00Z',
    window_closes_at: '2099-03-10T20:00:00Z',
  },
})

const deploy = {
  id: 'd-2',
  commit_sha: 'c8d7f0a0',
  short_sha: 'c8d7f0a',
  status: 'stalled',
  started_at: '2030-03-10T18:00:00Z',
  finished_at: null,
  log_url: 'https://github.com/x/y/actions/runs/1',
  message: 'Reminder email',
  actor: 'maya-builds',
}

const API: Record<string, () => Reply> = {
  'GET /api/teams/team-1': () => ({ body: builder }),
  'GET /api/team-readiness/teams/team-1': () => ({
    body: {
      team_id: 'team-1',
      role: 'builder',
      is_leader: false,
      environment: 'ready',
      items: [
        { key: 'intake', status: 'done', reason: 'complete' },
        { key: 'deploy', status: 'done', reason: 'live' },
      ],
      next_step: null,
      done: 2,
      total: 2,
    },
  }),
  'GET /api/deployments/teams/team-1': () => ({
    body: {
      team_id: 'team-1',
      app_url: 'https://lamplight.apps.example.org',
      state: 'failed',
      latest: deploy,
      live: { ...deploy, id: 'd-1', short_sha: 'f948ef9', status: 'succeeded' },
      recent: [deploy],
    },
  }),
  'GET /api/ai-usage/teams/team-1': () => ({
    body: {
      team_id: 'team-1',
      team_name: 'Lamplight',
      event_id: 'ev-1',
      status: 'near_limit',
      percent_used: 95,
      limiting: 'tokens',
      budget_percent_used: 17,
      used_usd: 8.84,
      budget_usd: 50.94,
      spend_cap_usd: 60,
      tokens_used: 1_900_000,
      tokens_limit: 2_000_000,
      requests_used: 140,
      requests_limit: 1500,
      rate_per_minute: 120,
      max_concurrent: 12,
      last_used_at: null,
      message: 'Your team has used 95% of its AI tokens.',
    },
  }),
  'GET /api/event-close/teams/team-1/window': () => ({
    body: {
      team_id: 'team-1',
      event_name: 'Build Night Beirut',
      timezone: 'Asia/Beirut',
      opens_at: '2020-03-10T16:00:00Z',
      closes_at: '2099-03-10T20:00:00Z',
      closed_early: false,
      state: 'open',
    },
  }),
}

function renderOverview() {
  stubApi(signedIn({ id: builder.my_user_id }), API)
  const router = createMemoryRouter(applyRouteGuards(routes, []), {
    initialEntries: ['/teams/team-1'],
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <main>
        <RouterProvider router={router} />
      </main>
    </QueryClientProvider>,
  )
}

describe('the Overview (audit T-01, T-03, T-07)', () => {
  it('puts the failed deploy first, above a finished checklist, with the team at a glance', async () => {
    const { container } = renderOverview()
    const next = within(await screen.findByTestId('next-step'))
    expect(next.getByText('Your latest change didn’t go live.')).toBeVisible()
    expect(next.getByRole('link', { name: 'See what went wrong' })).toHaveAttribute(
      'href',
      '?tab=build#section-app-logs',
    )
    const glance = within(screen.getByRole('region', { name: 'Your team at a glance' }))
    // The app: one word for its state, the address to copy.
    const app = within(await glance.findByTestId('status-app'))
    expect(app.getByText('Failed')).toBeVisible()
    expect(app.getByRole('button', { name: "Copy your app's address" })).toBeVisible()
    // The AI budget names the limit that binds, so 95% and $8.84 of $50.94 agree.
    const ai = within(glance.getByTestId('status-ai'))
    expect(ai.getByRole('meter', { name: 'Tokens (closest limit)' })).toHaveAttribute(
      'aria-valuenow',
      '95',
    )
    expect(ai.getByText(/\$8\.84 of \$50\.94 spent \(17%\)/)).toBeVisible()
    // The window counts down; the header says the event is live, not when it "starts".
    expect(within(glance.getByTestId('status-window')).getAllByText(/left/)[0]).toBeInTheDocument()
    expect(screen.getByText('Live')).toBeVisible()
    expect(screen.queryByText(/^Starts/)).toBeNull()
    expect(within(glance.getByTestId('status-setup')).getByText('2 of 2 done')).toBeVisible()
    expect((await axePage(container)).violations).toEqual([])
  })
})
