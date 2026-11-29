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

const heading = { name: 'Install / connect Claude Code' }

describe('Install / connect Claude Code section', () => {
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
    expect(screen.getByText(/Copied\. Paste it/)).toBeVisible()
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

  it('says when the installer is not ready on this server', async () => {
    renderTeam(builderView(), { body: { available: false, binaries: [] } })
    expect(await screen.findByText(/The installer isn't ready on this server yet/)).toBeVisible()
  })
})
