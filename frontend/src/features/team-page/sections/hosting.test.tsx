import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { applyRouteGuards } from '../../../app/auth/guards'
import { callTo, signedIn, stubApi, type Reply } from '../../../app/auth/testing'
import { axePage } from '../../../test/axe'
import type { Team } from '../../teams/api'
import { makeInvites, makeTeam, memberView } from '../../teams/testing'
import { routes } from '../routes'
import { safeDownloadUrl, type TeamClose } from './_hosting-api'

afterEach(() => {
  vi.unstubAllGlobals()
})

const TOKEN = 'a'.repeat(43)

function makeClose(overrides: Partial<TeamClose> = {}): TeamClose {
  return {
    team_id: 'team-1',
    environment_state: 'closed',
    scheduled_for: null,
    closed: true,
    policy_enabled: true,
    closes_at: '2030-03-14T20:00:00Z',
    finished_at: null,
    repository: {
      state: 'archived',
      full_name: 'faithtech-builds/lamplight',
      url: 'https://github.com/faithtech-builds/lamplight',
      transferred_url: null,
      transfer_to_login: null,
      offer_until: '2030-04-13T20:00:00Z',
      transfer_notice_until: null,
      can_cancel_transfer: false,
      can_request_transfer: false,
      transfer_blocker: null,
      last_transfer_problem: null,
      error: null,
    },
    app: {
      state: 'live',
      url: 'https://lamplight.bn1.apps.example',
      remove_at: '2030-03-28T20:00:00Z',
      removed_at: null,
      error: null,
    },
    database: {
      state: 'ready',
      copied_at: '2030-03-14T21:00:00Z',
      bytes: 2048,
      delete_at: '2030-04-13T20:00:00Z',
      deleted_at: null,
      can_download: true,
      error: null,
    },
    steps: [],
    ...overrides,
  }
}

function renderTeam(team: Team, routesMap: Record<string, (init?: RequestInit) => Reply>) {
  const mock = stubApi(signedIn({ id: team.my_user_id }), {
    'GET /api/teams/team-1': () => ({ body: team }),
    'GET /api/teams/team-1/invites': () => ({ body: makeInvites() }),
    ...routesMap,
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

async function afterSection() {
  const heading = await screen.findByRole('heading', { name: 'Hosting and after the event' })
  const section = heading.closest('section')
  if (!section) throw new Error('no section')
  return within(section)
}

const leader = makeTeam({ status: 'approved', decided_at: '2030-01-05T10:00:00Z' })
const member = memberView({ status: 'approved', decided_at: '2030-01-05T10:00:00Z' })

describe('Hosting and after the event section (E13.S2)', () => {
  it('says where to look before the event closes', async () => {
    renderTeam(member, {
      'GET /api/team-close/teams/team-1': () => ({
        body: makeClose({ closed: false, environment_state: 'ready' }),
      }),
    })
    const section = await afterSection()
    expect(await section.findByText(/When the event closes, this shows/)).toBeInTheDocument()
  })

  it('after the event ends, speaks in the past tense, and the app says nothing new goes live (#28)', async () => {
    const ended = { ...member, event: { ...member.event, ends_at: '2020-03-10T22:00:00Z' } }
    renderTeam(ended, {
      'GET /api/team-close/teams/team-1': () => ({
        body: makeClose({ closed: false, environment_state: 'ready' }),
      }),
      'GET /api/deployments/teams/team-1': () => ({
        body: {
          team_id: 'team-1',
          state: 'never_deployed',
          app_url: 'https://lamplight.apps.example.org',
          live: null,
          latest: null,
          recent: [],
        },
      }),
    })
    const section = await afterSection()
    expect(await section.findByText(/The event has ended. We're closing/)).toBeInTheDocument()
    expect(section.queryByText(/When the event closes/)).toBeNull()
    expect(await screen.findByText(/nothing new goes live here/)).toBeInTheDocument()
    expect(screen.queryByText(/goes live here within a few minutes/)).toBeNull()
  })

  it('shows when an early-approved team is scheduled to be set up', async () => {
    renderTeam(member, {
      'GET /api/team-close/teams/team-1': () => ({
        body: makeClose({
          closed: false,
          environment_state: 'approved',
          scheduled_for: '2030-03-07T18:00:00Z',
        }),
      }),
    })
    const section = await afterSection()
    expect(
      await section.findByText(/set up your team's hosting space and database on 7 March 2030/),
    ).toHaveTextContent('nothing costs money before then')
  })

  it('lets any member cancel a requested move during its notice', async () => {
    const pending = makeClose({
      repository: {
        ...makeClose().repository,
        state: 'transfer_requested',
        transfer_to_login: 'lena-leads',
        transfer_notice_until: '2030-03-15T12:00:00Z',
        can_cancel_transfer: true,
      },
    })
    const cancelled = makeClose({
      repository: {
        ...makeClose().repository,
        last_transfer_problem: 'The move was cancelled, so the repository stayed here.',
      },
    })
    const { mock } = renderTeam(member, {
      'GET /api/team-close/teams/team-1': () => ({ body: pending }),
      'POST /api/team-close/teams/team-1/transfer/cancel': () => ({ body: cancelled }),
    })
    const section = await afterSection()
    expect(await section.findByText(/unless someone on the team cancels/)).toHaveTextContent(
      '15 March 2030',
    )
    await userEvent.click(section.getByRole('button', { name: 'Cancel the move' }))
    expect(await section.findByText(/The move was cancelled/)).toBeInTheDocument()
    expect(callTo(mock, '/api/team-close/teams/team-1/transfer/cancel').count).toBe(1)
  })

  it('shows the repository, app and database with their dates, accessibly', async () => {
    const { container } = renderTeam(member, {
      'GET /api/team-close/teams/team-1': () => ({ body: makeClose() }),
    })
    const section = await afterSection()
    expect(
      await section.findByText(/read-only now and stays in FaithTech's GitHub/),
    ).toHaveTextContent('13 April 2030')
    expect(section.getByText(/stays online until 28 March 2030/)).toBeInTheDocument()
    expect(section.getByText(/\(2 KB\)/)).toBeInTheDocument()
    expect(section.queryByRole('button', { name: 'Move it to my GitHub account' })).toBeNull()
    expect(section.getByRole('link', { name: /Open the repository on GitHub/ })).toHaveAttribute(
      'href',
      'https://github.com/faithtech-builds/lamplight',
    )
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('lets the leader move the repository to their GitHub account', async () => {
    const asked = makeClose({
      repository: {
        ...makeClose().repository,
        state: 'transfer_requested',
        transfer_to_login: 'lena-leads',
      },
    })
    const ready = makeClose({
      repository: { ...makeClose().repository, can_request_transfer: true },
    })
    const { mock } = renderTeam(leader, {
      'GET /api/team-close/teams/team-1': () => ({ body: ready }),
      'POST /api/team-close/teams/team-1/transfer': () => ({ body: asked }),
    })
    const section = await afterSection()
    await userEvent.click(
      await section.findByRole('button', { name: 'Move it to my GitHub account' }),
    )
    expect(await section.findByText(/moving it to lena-leads's GitHub account/)).toBeInTheDocument()
    expect(callTo(mock, '/api/team-close/teams/team-1/transfer').count).toBe(1)
  })

  it("explains why the leader can't ask yet", async () => {
    const blocked = makeClose({
      repository: {
        ...makeClose().repository,
        transfer_blocker: 'Add your GitHub username in your team’s intake first.',
      },
    })
    renderTeam(leader, { 'GET /api/team-close/teams/team-1': () => ({ body: blocked }) })
    const section = await afterSection()
    expect(await section.findByText(/Add your GitHub username/)).toBeInTheDocument()
  })

  it('downloads the database through a fresh link', async () => {
    const assign = vi.fn()
    vi.stubGlobal('location', {
      assign,
      origin: window.location.origin,
      href: window.location.href,
      pathname: window.location.pathname,
      search: window.location.search,
      hash: window.location.hash,
    })
    const { mock } = renderTeam(member, {
      'GET /api/team-close/teams/team-1': () => ({ body: makeClose() }),
      'POST /api/team-close/teams/team-1/database-download': () => ({
        body: {
          url: `/api/team-close/downloads/${TOKEN}`,
          expires_at: '2030-03-15T10:10:00Z',
          filename: 'lamplight-database.dump',
        },
      }),
    })
    const section = await afterSection()
    await userEvent.click(await section.findByRole('button', { name: 'Download the database' }))
    await vi.waitFor(() => {
      expect(assign).toHaveBeenCalledWith(`/api/team-close/downloads/${TOKEN}`)
    })
    expect(callTo(mock, '/api/team-close/teams/team-1/database-download').count).toBe(1)
  })

  it('shows what was removed and deleted at the end', async () => {
    renderTeam(member, {
      'GET /api/team-close/teams/team-1': () => ({
        body: makeClose({
          repository: {
            ...makeClose().repository,
            state: 'transferred',
            transfer_to_login: 'lena-leads',
            transferred_url: 'https://github.com/lena-leads/lamplight',
          },
          app: { ...makeClose().app, state: 'removed', removed_at: '2030-03-28T20:00:00Z' },
          database: {
            ...makeClose().database,
            state: 'deleted',
            can_download: false,
            deleted_at: '2030-04-13T20:00:00Z',
          },
        }),
      }),
    })
    const section = await afterSection()
    expect(await section.findByText(/in lena-leads's GitHub account now/)).toBeInTheDocument()
    expect(section.getByRole('link', { name: /Open the repository/ })).toHaveAttribute(
      'href',
      'https://github.com/lena-leads/lamplight',
    )
    expect(section.getByText(/removed on 28 March 2030/)).toBeInTheDocument()
    expect(section.getByText(/deleted on 13 April 2030/)).toBeInTheDocument()
    expect(section.queryByRole('button', { name: 'Download the database' })).toBeNull()
  })

  it('only follows its own download path', () => {
    expect(safeDownloadUrl(`/api/team-close/downloads/${TOKEN}`)).toBe(
      `/api/team-close/downloads/${TOKEN}`,
    )
    expect(safeDownloadUrl('https://evil.example/x')).toBeNull()
    expect(safeDownloadUrl('/api/team-close/downloads/../../x')).toBeNull()
  })
})
