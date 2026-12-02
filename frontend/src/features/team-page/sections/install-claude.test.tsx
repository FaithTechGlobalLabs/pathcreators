import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { applyRouteGuards } from '../../../app/auth/guards'
import { signedIn, stubApi, type Reply } from '../../../app/auth/testing'
import { axePage } from '../../../test/axe'
import type { Team } from '../../teams/api'
import { DANIEL, makeTeam, memberView } from '../../teams/testing'
import { routes } from '../routes'

const RELEASE = {
  available: true,
  version: '0.1.0',
  unix_command: 'curl -fsSL http://127.0.0.1:58173/api/creator/install.sh | sh',
  windows_command: 'irm http://127.0.0.1:58173/api/creator/install.ps1 | iex',
  checksums_url: 'http://127.0.0.1:58173/api/creator/download/SHA256SUMS',
  signature_url: 'http://127.0.0.1:58173/api/creator/download/SHA256SUMS.minisig',
  binaries: [],
}

afterEach(() => {
  vi.unstubAllGlobals()
})

/** Daniel (a builder) looks at his team page. */
function builderView(overrides: Partial<Team> = {}): Team {
  return makeTeam({
    status: 'approved',
    my_user_id: DANIEL.user_id,
    my_role: 'member',
    permissions: { manage: false, edit_own_flag: true, leave: true, changes_open: true },
    ...overrides,
  })
}

function renderTeam(team: Team, release: Reply = { body: RELEASE }) {
  stubApi(signedIn({ id: team.my_user_id }), {
    'GET /api/teams/team-1': () => ({ body: team }),
    'GET /api/creator/release': () => release,
  })
  const router = createMemoryRouter(applyRouteGuards(routes, []), {
    initialEntries: ['/teams/team-1?tab=build'],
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

const heading = { name: 'Creator on your laptop' }

describe('Creator on your laptop section', () => {
  it('shows builders the one-liner for their OS, with tabs for the others', async () => {
    const user = userEvent.setup()
    vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue('Mozilla/5.0 (Windows NT 10.0)')
    const { container } = renderTeam(builderView())
    expect(await screen.findByRole('heading', heading)).toBeVisible()
    expect(await screen.findByText(RELEASE.windows_command)).toBeVisible()
    expect(screen.getByRole('tab', { name: 'Windows' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByText(/Open PowerShell/)).toBeVisible()
    expect((await axePage(container)).violations).toEqual([])

    await user.click(screen.getByRole('tab', { name: 'macOS' }))
    expect(screen.getByText(RELEASE.unix_command)).toBeVisible()
    expect(screen.getByText(/Open Terminal/)).toBeVisible()
    // Arrow keys move between tabs.
    await user.keyboard('{ArrowRight}')
    expect(screen.getByRole('tab', { name: 'Windows' })).toHaveFocus()
    await user.keyboard('{ArrowRight}')
    expect(screen.getByRole('tab', { name: 'Linux' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByText(RELEASE.unix_command)).toBeVisible()
    expect(screen.getByText(/creator whoami/)).toBeVisible()
    expect((await axePage(container)).violations).toEqual([])
  })

  it('copies the command', async () => {
    const user = userEvent.setup()
    vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue('Mozilla/5.0 (X11; Linux x86_64)')
    renderTeam(builderView())
    await screen.findByText(RELEASE.unix_command)
    await user.click(screen.getByRole('button', { name: 'Copy the command' }))
    expect(await navigator.clipboard.readText()).toBe(RELEASE.unix_command)
  })

  it('after the event ends, shows no installer (#28)', async () => {
    const team = builderView()
    renderTeam({ ...team, event: { ...team.event, ends_at: '2020-03-10T22:00:00Z' } })
    expect(
      await screen.findByText(/The event has ended, so Creator can't reach Claude/),
    ).toBeInTheDocument()
    expect(screen.queryByText(/Paste this command/)).toBeNull()
  })

  it('is hidden from people who are not builders', async () => {
    renderTeam(memberView({ status: 'approved' }))
    expect(await screen.findByRole('heading', { name: 'Lamplight', level: 1 })).toBeVisible()
    expect(screen.queryByRole('heading', heading)).not.toBeInTheDocument()
  })

  it('says sign-in waits for approval on a pending team', async () => {
    renderTeam(builderView({ status: 'pending' }))
    expect(await screen.findByText(/Signing in works once your team is approved/)).toBeVisible()
  })

  it('once Creator is signed in, says so first and folds the steps away', async () => {
    stubApi(signedIn({ id: DANIEL.user_id }), {
      'GET /api/teams/team-1': () => ({ body: builderView() }),
      'GET /api/creator/release': () => ({ body: { available: false, binaries: [] } }),
      'GET /api/team-readiness/teams/team-1': () => ({
        body: {
          team_id: 'team-1',
          role: 'builder',
          is_leader: false,
          environment: 'ready',
          items: [{ key: 'creator', status: 'done', reason: 'signed_in' }],
          next_step: null,
          done: 1,
          total: 1,
        },
      }),
    })
    const router = createMemoryRouter(applyRouteGuards(routes, []), {
      initialEntries: ['/teams/team-1?tab=build'],
    })
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={client}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    )
    expect(
      await screen.findByText('Creator is signed in to your team on your laptop.'),
    ).toBeVisible()
    // Never "Done" and "the installer isn't ready" at once (audit T-07).
    expect(screen.queryByText(/The installer isn't ready/)).toBeNull()
  })

  it('says when the installer is not ready on this server', async () => {
    renderTeam(builderView(), { body: { available: false, binaries: [] } })
    expect(await screen.findByText(/The installer isn't ready on this server yet/)).toBeVisible()
  })
})
