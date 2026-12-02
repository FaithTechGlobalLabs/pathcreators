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
import { inZone, type TeamWindow } from './ai-access-times'

afterEach(() => {
  vi.unstubAllGlobals()
})

function makeWindow(overrides: Partial<TeamWindow> = {}): TeamWindow {
  return {
    team_id: 'team-1',
    event_name: 'Build Night Beirut',
    timezone: 'Asia/Beirut',
    opens_at: '2030-03-14T16:00:00Z',
    closes_at: '2030-03-14T20:00:00Z',
    closed_early: false,
    state: 'open',
    ...overrides,
  }
}

function renderTeam(team: Team, times: () => Reply) {
  const mock = stubApi(signedIn({ id: team.my_user_id }), {
    'GET /api/teams/team-1': () => ({ body: team }),
    'GET /api/teams/team-1/invites': () => ({ body: makeInvites() }),
    'GET /api/event-close/teams/team-1/window': times,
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

async function accessSection() {
  const heading = await screen.findByRole('heading', { name: 'AI access' })
  const section = heading.closest('section')
  if (!section) throw new Error('no section')
  return within(section)
}

const approved = memberView({ status: 'approved', decided_at: '2030-01-05T10:00:00Z' })

describe('AI access section (E13.S1)', () => {
  it('formats times in the event time zone with am and pm', () => {
    expect(inZone('2030-03-14T20:00:00Z', 'Asia/Beirut')).toBe('Thursday 14 March at 10:00 pm')
    expect(inZone('2030-03-14T22:30:00Z', 'Asia/Beirut')).toBe('Friday 15 March at 12:30 am')
    expect(inZone('2030-03-14T20:00:00Z', 'Not/AZone')).toBe('Thursday 14 March at 8:00 pm')
  })

  it('shows when AI access closes while it is open, in the event time zone', async () => {
    const { container } = renderTeam(approved, () => ({ body: makeWindow() }))
    const section = await accessSection()
    expect(
      await section.findByText('AI access is open until Thursday 14 March at 10:00 pm.'),
    ).toBeInTheDocument()
    expect(section.getByText(/Times are in Asia\/Beirut time/)).toBeInTheDocument()
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('shows both times before it opens', async () => {
    renderTeam(approved, () => ({ body: makeWindow({ state: 'upcoming' }) }))
    const section = await accessSection()
    expect(
      await section.findByText(
        'AI access opens on Thursday 14 March at 6:00 pm and closes on Thursday 14 March at 10:00 pm.',
      ),
    ).toBeInTheDocument()
  })

  it('says it closed early, and that the code is safe', async () => {
    renderTeam(approved, () => ({ body: makeWindow({ state: 'closed', closed_early: true }) }))
    const section = await accessSection()
    expect(
      await section.findByText('AI access was closed early on Thursday 14 March at 10:00 pm.'),
    ).toBeInTheDocument()
    expect(
      section.getByText('Your code is safe in your repository and on your laptop.'),
    ).toBeInTheDocument()
  })

  it('stays quiet if the times cannot be loaded', async () => {
    renderTeam(approved, () => ({ status: 404, body: { detail: { code: 'not_found' } } }))
    const section = await accessSection()
    await vi.waitFor(() => {
      expect(section.queryByRole('status')).not.toBeInTheDocument()
    })
    expect(section.queryByText(/AI access is/)).not.toBeInTheDocument()
  })

  it('is not shown before the team is approved', async () => {
    renderTeam(memberView(), () => ({ body: makeWindow() }))
    await screen.findByRole('heading', { level: 1 })
    expect(screen.queryByRole('heading', { name: 'AI access' })).not.toBeInTheDocument()
  })
})
