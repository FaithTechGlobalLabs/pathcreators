import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { applyRouteGuards } from '../../../app/auth/guards'
import { problem, signedIn, stubApi, type Reply } from '../../../app/auth/testing'
import { axePage } from '../../../test/axe'
import type { Team } from '../../teams/api'
import { makeInvites, memberView } from '../../teams/testing'
import { routes } from '../routes'
import type { Deployment, TeamDeployments } from './deployments'

afterEach(() => {
  vi.unstubAllGlobals()
})

const APP = 'https://lamplight.bn1.apps.pathcreators.example/'
const LOG = 'https://github.com/faithtech-builds/bn1-lamplight-0a/actions/runs/900/attempts/1'

function deploy(overrides: Partial<Deployment> = {}): Deployment {
  return {
    id: 'd-1',
    commit_sha: 'c0ffee1234567890c0ffee1234567890c0ffee12',
    short_sha: 'c0ffee1',
    status: 'succeeded',
    started_at: '2030-01-05T10:00:00Z',
    finished_at: '2030-01-05T10:02:00Z',
    log_url: LOG,
    actor: 'maya-builds',
    message: null,
    ...overrides,
  }
}

function deployments(overrides: Partial<TeamDeployments> = {}): TeamDeployments {
  const live = deploy()
  return {
    team_id: 'team-1',
    state: 'live',
    app_url: APP,
    live,
    latest: live,
    recent: [live],
    ...overrides,
  }
}

function renderTeam(team: Team, reply: () => Reply) {
  const mock = stubApi(signedIn({ id: team.my_user_id }), {
    'GET /api/teams/team-1': () => ({ body: team }),
    'GET /api/teams/team-1/invites': () => ({ body: makeInvites() }),
    'GET /api/deployments/teams/team-1': reply,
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

async function appSection() {
  const heading = await screen.findByRole('heading', { name: 'Your app' })
  const section = heading.closest('section')
  if (!section) throw new Error('no section')
  return within(section)
}

const approved = memberView({ status: 'approved', decided_at: '2030-01-05T09:00:00Z' })

describe('Your app section (E07.S4)', () => {
  it('shows a live app with its address, the commit and a link to open it', async () => {
    const { container } = renderTeam(approved, () => ({ body: deployments() }))
    const section = await appSection()
    expect(await section.findByText('Live', { selector: '[role=status]' })).toBeVisible()
    expect(section.getByRole('textbox', { name: "Your team's web address" })).toHaveValue(APP)
    expect(section.getByRole('button', { name: "Copy your app's address" })).toBeVisible()
    const open = section.getByRole('link', { name: /^Open your app/ })
    expect(open).toHaveAttribute('href', APP)
    expect(open).toHaveAttribute('target', '_blank')
    expect(open).toHaveAttribute('rel', 'noopener noreferrer')
    const recent = section.getByRole('list', { name: 'Recent deploys' })
    expect(within(recent).getByText('c0ffee1')).toBeVisible()
    expect(within(recent).getByText('Sat, 5 Jan 2030, 12:00')).toBeVisible()
    expect(within(recent).getByText('by maya-builds')).toBeVisible()
    expect(within(recent).getByRole('link', { name: /^Log/ })).toHaveAttribute('href', LOG)
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('shows a deploy in progress', async () => {
    const running = deploy({ status: 'in_progress', finished_at: null })
    renderTeam(approved, () => ({
      body: deployments({ state: 'deploying', live: null, latest: running, recent: [running] }),
    }))
    const section = await appSection()
    expect(await section.findByText('Deploying', { selector: '[role=status]' })).toBeVisible()
    expect(section.getByText(/Commit/)).toHaveTextContent('Commit c0ffee1, started')
    expect(section.queryByRole('link', { name: /^Open your app/ })).toBeNull()
    expect(section.getByText(/Push a change to/)).toBeVisible()
  })

  it('explains a failed deploy, keeps the working version live and links to the run', async () => {
    const good = deploy({ id: 'd-1', short_sha: 'aaaaaaa' })
    const bad = deploy({ id: 'd-2', short_sha: 'bbbbbbb', status: 'failed' })
    const { container } = renderTeam(approved, () => ({
      body: deployments({ state: 'failed', live: good, latest: bad, recent: [bad, good] }),
    }))
    const section = await appSection()
    expect(await section.findByText('Failed', { selector: '[role=status]' })).toBeVisible()
    // One word per state, the same in the history: the working deploy is the live one.
    const recent = within(section.getByRole('list', { name: 'Recent deploys' }))
    expect(recent.getByText('Live')).toBeVisible()
    expect(recent.getByText('Failed')).toBeVisible()
    expect(section.getByText(/The deploy of commit/)).toHaveTextContent(
      'The deploy of commit bbbbbbb failed.',
    )
    expect(
      section.getByText(/still shows the last version that worked \(commit aaaaaaa\)/),
    ).toBeVisible()
    expect(section.getByRole('link', { name: /^See what happened/ })).toHaveAttribute('href', LOG)
    expect(section.getByRole('link', { name: /^Open your app/ })).toBeVisible()
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('before the first deploy, and before the address exists', async () => {
    renderTeam(approved, () => ({
      body: deployments({ state: 'never_deployed', live: null, latest: null, recent: [] }),
    }))
    let section = await appSection()
    expect(await section.findByText('Not deployed yet')).toBeVisible()
    expect(section.getByText(/goes live here within a few minutes/)).toBeVisible()
    vi.unstubAllGlobals()

    document.body.innerHTML = ''
    renderTeam(approved, () => ({
      body: deployments({
        state: 'no_address',
        app_url: null,
        live: null,
        latest: null,
        recent: [],
      }),
    }))
    section = await appSection()
    expect(await section.findByText('Setting up', { selector: '[role=status]' })).toBeVisible()
    expect(section.getByText(/setting up your team's web address/)).toBeVisible()
  })

  it('never links to anything but https', async () => {
    const sneaky = deploy({ log_url: 'javascript:alert(1)' })
    renderTeam(approved, () => ({
      body: deployments({
        app_url: 'http://example.org',
        live: sneaky,
        latest: sneaky,
        recent: [sneaky],
      }),
    }))
    const section = await appSection()
    expect(await section.findByText(/setting up your team's web address/)).toBeVisible()
    expect(section.queryByRole('link')).toBeNull()
  })

  it('is hidden before approval, and tells non-members it is the team’s', async () => {
    renderTeam(memberView(), () => ({ body: deployments() }))
    await screen.findByRole('heading', { name: 'Lamplight', level: 1 })
    expect(screen.queryByRole('heading', { name: 'Your app' })).toBeNull()
    vi.unstubAllGlobals()

    document.body.innerHTML = ''
    renderTeam(approved, () => problem(404, 'team_not_found'))
    const section = await appSection()
    expect(await section.findByText("Only the team's members can see its app.")).toBeVisible()
  })
})
