import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { applyRouteGuards } from '../../../app/auth/guards'
import { signedIn, stubApi } from '../../../app/auth/testing'
import { axePage } from '../../../test/axe'
import type { Team } from '../../teams/api'
import { makeInvites, makeTeam, memberView } from '../../teams/testing'
import { routes } from '../routes'

afterEach(() => {
  vi.unstubAllGlobals()
})

function renderTeam(team: Team) {
  stubApi(signedIn({ id: team.my_user_id }), {
    'GET /api/teams/team-1': () => ({ body: team }),
    'GET /api/teams/team-1/invites': () => ({ body: makeInvites() }),
  })
  const router = createMemoryRouter(applyRouteGuards(routes, []), {
    initialEntries: ['/teams/team-1?tab=team'],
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

describe('approval section', () => {
  it('a pending team knows what happens next', async () => {
    renderTeam(memberView())
    expect(await screen.findByRole('heading', { name: 'Approval' })).toBeVisible()
    expect(screen.getByText(/An event manager will look at your team/)).toBeVisible()
  })

  it("an approved team sees when, and the manager's note", async () => {
    const { container } = renderTeam(
      memberView({
        status: 'approved',
        decided_at: '2030-01-05T10:00:00Z',
        decision_reason: 'Welcome aboard!',
      }),
    )
    expect(
      await screen.findByText(/Your team is approved \(Sat, 5 Jan 2030, 12:00\)/),
    ).toBeVisible()
    expect(screen.getByText('Welcome aboard!')).toBeVisible()
    expect(screen.getByText('Approved')).toBeVisible()
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('a rejected team reads why, with no axe violations', async () => {
    const { container } = renderTeam(
      makeTeam({
        status: 'rejected',
        decided_at: '2030-01-05T10:00:00Z',
        decision_reason: 'Your project summary is empty.',
      }),
    )
    expect(await screen.findByText("Your event manager didn't approve this team.")).toBeVisible()
    expect(screen.getByText('Your project summary is empty.')).toBeVisible()
    expect(screen.getByText('Not approved')).toBeVisible()
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('a withdrawn team has no approval section', async () => {
    renderTeam(makeTeam({ status: 'withdrawn', members: [], withdrawn_at: '2030-01-05T10:00:00Z' }))
    expect(await screen.findByText('This team was withdrawn.')).toBeVisible()
    expect(screen.queryByRole('heading', { name: 'Approval' })).toBeNull()
  })
})
