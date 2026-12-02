import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { applyRouteGuards } from '../../../app/auth/guards'
import { callTo, problem, signedIn, stubApi } from '../../../app/auth/testing'
import { axePage } from '../../../test/axe'
import type { MemberInvite, TeamRepository } from '../../team-repo/api'
import type { Team } from '../../teams/api'
import { DANIEL, makeInvites, makeTeam } from '../../teams/testing'
import { routes } from '../routes'

afterEach(() => {
  vi.unstubAllGlobals()
})

const REPO_URL = '/api/team-repository/teams/team-1'
const RESEND_URL = `${REPO_URL}/members/${DANIEL.user_id}/resend`
const heading = { name: "Your team's code on your computer" }

/** Daniel (a builder) looks at his approved team's page. */
function builderView(overrides: Partial<Team> = {}): Team {
  return makeTeam({
    status: 'approved',
    my_user_id: DANIEL.user_id,
    my_role: 'member',
    permissions: { manage: false, edit_own_flag: true, leave: true, changes_open: true },
    ...overrides,
  })
}

function mine(overrides: Partial<MemberInvite> = {}): MemberInvite {
  return {
    user_id: DANIEL.user_id,
    display_name: DANIEL.display_name,
    is_leader: false,
    is_builder: true,
    github_login: 'daniel-pcdemo-x9',
    status: 'pending',
    invited_at: '2030-01-05T10:00:00Z',
    accepted_at: null,
    accepted_login: null,
    error: null,
    can_resend: true,
    ...overrides,
  }
}

function repository(me: Partial<MemberInvite> = {}, extra: Partial<TeamRepository> = {}) {
  return {
    team_id: 'team-1',
    stage: 'ready',
    environment_state: 'ready',
    can_create: false,
    suggested_name: 'build-night-lamplight-3f2a9c',
    repository: {
      name: 'build-night-lamplight-3f2a9c',
      full_name: 'faithtech-builds/build-night-lamplight-3f2a9c',
      url: 'https://github.com/faithtech-builds/build-night-lamplight-3f2a9c',
    },
    error: null,
    missing_usernames: [],
    members: [mine(me)],
    resends_per_day: 3,
    ...extra,
  } satisfies TeamRepository
}

function renderPage(team: Team, routesExtra: Parameters<typeof stubApi>[1] = {}) {
  const mock = stubApi(signedIn({ id: team.my_user_id }), {
    'GET /api/teams/team-1': () => ({ body: team }),
    'GET /api/teams/team-1/invites': () => ({ body: makeInvites() }),
    'GET /api/creator/release': () => ({ body: { available: false } }),
    ...routesExtra,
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

async function steps() {
  return within(await screen.findByRole('list', { name: "Your steps to your team's code" }))
}

describe("Your team's code on your computer", () => {
  it('a pending invitation links to GitHub and can be sent again', async () => {
    const user = userEvent.setup()
    const { container, mock } = renderPage(builderView(), {
      [`GET ${REPO_URL}`]: () => ({ body: repository() }),
      [`POST ${RESEND_URL}`]: () => ({ body: repository() }),
    })
    expect(await screen.findByRole('heading', heading)).toBeVisible()
    const list = await steps()
    const open = list.getByRole('link', { name: 'Open your invitation on GitHub' })
    expect(open).toHaveAttribute(
      'href',
      'https://github.com/faithtech-builds/build-night-lamplight-3f2a9c/invitations',
    )
    expect(list.getByText(/signed in as @daniel-pcdemo-x9/)).toBeVisible()
    expect(list.getByText(/Once you've accepted, run/)).toBeVisible()
    expect(list.queryByText('Done')).toBeNull()
    expect(await axePage(container)).toHaveNoViolations()

    await user.click(list.getByRole('button', { name: 'Send me a new invitation' }))
    expect(await list.findByText(/A new invitation is on its way/)).toBeVisible()
    expect(callTo(mock, RESEND_URL).count).toBe(1)
  })

  it('once accepted, says how creator setup gets the code', async () => {
    const { container } = renderPage(builderView(), {
      [`GET ${REPO_URL}`]: () => ({
        body: repository({
          status: 'accepted',
          accepted_login: 'daniel-pcdemo-x9',
          can_resend: false,
        }),
      }),
    })
    const list = await steps()
    expect(list.getByText('You joined as @daniel-pcdemo-x9 on GitHub.')).toBeVisible()
    expect(list.getByText('Done')).toBeVisible()
    // Every command can be copied (audit T-05).
    expect(list.getByRole('region', { name: "Download your team's code" })).toHaveTextContent(
      'creator setup',
    )
    expect(list.getByRole('button', { name: 'Copy creator setup' })).toBeVisible()
    expect(list.getByText('PathCreators/build-night-lamplight-3f2a9c')).toBeVisible()
    // The less common commands are one click away.
    await userEvent.click(list.getByText(/Prefer another folder/))
    expect(list.getByRole('button', { name: 'Copy creator repo folder' })).toBeVisible()
    expect(list.queryByRole('button', { name: /Send me a new invitation/ })).toBeNull()
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('waits for the leader, or for a GitHub username', async () => {
    renderPage(builderView(), {
      [`GET ${REPO_URL}`]: () => ({
        body: repository({ status: 'not_invited' }, { stage: 'can_create', repository: null }),
      }),
    })
    expect(
      (await steps()).getByText(/Your team leader creates the team's repository first/),
    ).toBeVisible()
  })

  it('tells a builder without a GitHub username where to add it', async () => {
    renderPage(builderView(), {
      [`GET ${REPO_URL}`]: () => ({
        body: repository({ status: 'no_username', github_login: null, can_resend: false }),
      }),
    })
    expect((await steps()).getByText(/Add your GitHub username in your intake/)).toBeVisible()
  })

  it('says plainly when a new invitation is refused', async () => {
    const user = userEvent.setup()
    renderPage(builderView(), {
      [`GET ${REPO_URL}`]: () => ({ body: repository({ status: 'expired' }) }),
      [`POST ${RESEND_URL}`]: () => problem(429, 'resend_limit'),
    })
    const list = await steps()
    expect(list.getByText(/Your invitation expired/)).toBeVisible()
    await user.click(list.getByRole('button', { name: 'Send me a new invitation' }))
    expect(await list.findByRole('alert')).toBeVisible()
  })

  it('is only for builders', async () => {
    renderPage(makeTeam({ status: 'approved' }), {
      [`GET ${REPO_URL}`]: () => ({ body: repository() }),
    })
    expect(await screen.findByRole('heading', { name: 'Repository' })).toBeVisible()
    expect(screen.queryByRole('heading', heading)).toBeNull()
  })
})
