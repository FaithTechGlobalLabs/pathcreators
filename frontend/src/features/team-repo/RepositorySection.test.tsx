import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { applyRouteGuards } from '../../app/auth/guards'
import { callTo, problem, signedIn, stubApi } from '../../app/auth/testing'
import { axePage } from '../../test/axe'
import { routes } from '../team-page/routes'
import type { Team } from '../teams/api'
import { makeInvites, makeTeam, memberView } from '../teams/testing'
import { refetchEvery, type MemberInvite, type TeamRepository } from './api'

afterEach(() => {
  vi.unstubAllGlobals()
})

const REPO_URL = '/api/team-repository/teams/team-1'

function invite(overrides: Partial<MemberInvite> = {}): MemberInvite {
  return {
    user_id: 'user-lead',
    display_name: 'Lina Haddad',
    is_leader: true,
    is_builder: false,
    github_login: 'linah-pcdemo-x9',
    status: 'pending',
    invited_at: '2030-01-05T10:00:00Z',
    accepted_at: null,
    accepted_login: null,
    error: null,
    can_resend: true,
    ...overrides,
  }
}

function repository(overrides: Partial<TeamRepository> = {}): TeamRepository {
  return {
    team_id: 'team-1',
    stage: 'can_create',
    environment_state: 'awaiting_repo',
    can_create: true,
    suggested_name: 'build-night-lamplight-3f2a9c',
    repository: null,
    error: null,
    missing_usernames: [{ user_id: 'user-2', display_name: 'Daniel Saad', reason: 'missing' }],
    members: [],
    resends_per_day: 3,
    ...overrides,
  }
}

const READY = repository({
  stage: 'ready',
  environment_state: 'ready',
  can_create: false,
  repository: {
    name: 'build-night-lamplight-3f2a9c',
    full_name: 'faithtech-builds/build-night-lamplight-3f2a9c',
    url: 'https://github.com/faithtech-builds/build-night-lamplight-3f2a9c',
  },
  missing_usernames: [],
  members: [
    invite({ can_resend: false, status: 'accepted', accepted_login: 'linah-pcdemo-x9' }),
    invite({
      user_id: 'user-1',
      display_name: 'Maya Cohen',
      is_leader: false,
      github_login: 'mayac-pcdemo-x9',
      status: 'expired',
    }),
    invite({
      user_id: 'user-2',
      display_name: 'Daniel Saad',
      is_leader: false,
      is_builder: true,
      github_login: null,
      status: 'no_username',
      can_resend: false,
    }),
  ],
})

function renderPage(
  team: Team,
  routesExtra: Parameters<typeof stubApi>[1] = {},
  tab: 'build' | 'team' = 'build',
) {
  const mock = stubApi(signedIn({ id: team.my_user_id }), {
    'GET /api/teams/team-1': () => ({ body: team }),
    'GET /api/teams/team-1/invites': () => ({ body: makeInvites() }),
    ...routesExtra,
  })
  const router = createMemoryRouter(applyRouteGuards(routes, []), {
    initialEntries: [`/teams/team-1?tab=${tab}`],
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

const approved = makeTeam({ status: 'approved' })

describe('repository section', () => {
  it('the leader creates the repository with the suggested name', async () => {
    const user = userEvent.setup()
    const { container, mock } = renderPage(approved, {
      [`GET ${REPO_URL}`]: () => ({ body: repository() }),
      [`POST ${REPO_URL}`]: () => ({
        body: repository({ stage: 'creating', environment_state: 'creating_repo' }),
      }),
    })
    expect(await screen.findByRole('heading', { name: 'Repository' })).toBeVisible()
    const name = await screen.findByLabelText('Repository name')
    expect(name).toHaveValue('build-night-lamplight-3f2a9c')
    expect(
      screen.getByText('Daniel Saad needs to add a GitHub username before they can be invited.'),
    ).toBeVisible()
    expect(screen.getByText(/You can create the repository now/)).toBeVisible()
    expect(await axePage(container)).toHaveNoViolations()

    await user.click(screen.getByRole('button', { name: 'Create repository' }))
    expect(await screen.findByText(/Creating your repository and inviting your team/)).toBeVisible()
    const post = mock.mock.calls.find(
      ([input, init]) => init?.method === 'POST' && input === REPO_URL,
    )
    expect(post?.[1]?.body).toBe(JSON.stringify({ name: 'build-night-lamplight-3f2a9c' }))
  })

  it('shows why a name was refused', async () => {
    const user = userEvent.setup()
    renderPage(approved, {
      [`GET ${REPO_URL}`]: () => ({ body: repository() }),
      [`POST ${REPO_URL}`]: () => ({
        status: 422,
        body: {
          detail: {
            code: 'invalid_name',
            message: 'Use only lower-case letters, numbers and single hyphens, like bn1-lumen.',
          },
        },
      }),
    })
    const name = await screen.findByLabelText('Repository name')
    await user.clear(name)
    await user.type(name, 'Our Repo')
    await user.click(screen.getByRole('button', { name: 'Create repository' }))
    expect(
      await screen.findByText(/Use only lower-case letters, numbers and single hyphens/),
    ).toBeVisible()
    expect(name).toHaveAttribute('aria-invalid', 'true')
  })

  it('members see that the leader creates it', async () => {
    renderPage(memberView({ status: 'approved' }), {
      [`GET ${REPO_URL}`]: () => ({ body: repository({ can_create: false }) }),
    })
    expect(await screen.findByText(/Your team leader creates it from this page/)).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Create repository' })).toBeNull()
  })

  it('sums up who has joined on GitHub, with a link to the members table', async () => {
    const { container } = renderPage(approved, { [`GET ${REPO_URL}`]: () => ({ body: READY }) })
    expect(await screen.findByTestId('github-joined')).toHaveTextContent(
      '1 of 3 people have joined on GitHub · 2 still need to accept',
    )
    expect(screen.getByRole('link', { name: 'See everyone’s GitHub invitation' })).toHaveAttribute(
      'href',
      '?tab=team#section-members',
    )
    expect(screen.getByRole('textbox', { name: 'Repository' })).toHaveValue(
      'faithtech-builds/build-night-lamplight-3f2a9c',
    )
    expect(screen.getByRole('link', { name: /^Open the repository on GitHub/ })).toHaveAttribute(
      'href',
      'https://github.com/faithtech-builds/build-night-lamplight-3f2a9c',
    )
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('each person’s invitation is in the members table; the leader resends an expired one', async () => {
    const user = userEvent.setup()
    const resent = {
      ...READY,
      members: READY.members.map((m) =>
        m.user_id === 'user-1' ? { ...m, status: 'pending' as const } : m,
      ),
    }
    const { mock } = renderPage(
      approved,
      {
        [`GET ${REPO_URL}`]: () => ({ body: READY }),
        [`POST ${REPO_URL}/members/user-1/resend`]: () => ({ body: resent }),
      },
      'team',
    )
    await screen.findByRole('table', { name: 'Team members' })
    const row = (name: string) =>
      within(screen.getByRole('rowheader', { name: new RegExp(name) }).closest('tr') as HTMLElement)
    expect(await row('Lina Haddad').findByText('Joined')).toBeInTheDocument()
    expect(row('Lina Haddad').getByText('@linah-pcdemo-x9')).toBeVisible()
    expect(row('Maya Cohen').getByText('Invitation expired')).toBeVisible()
    expect(row('Daniel Saad').getByText('Not added yet')).toBeVisible()

    await user.click(screen.getByRole('button', { name: 'Actions for Maya Cohen' }))
    await user.click(await screen.findByRole('menuitem', { name: 'Resend GitHub invitation' }))
    await waitFor(() => {
      expect(row('Maya Cohen').getByText('Invitation sent')).toBeVisible()
    })
    expect(callTo(mock, `${REPO_URL}/members/user-1/resend`).count).toBe(1)
  })

  it('flags an orphaned repository and a repo-wide deploy secret', async () => {
    const view = {
      ...READY,
      orphaned_repository: 'faithtech-builds/old-attempt',
      deploy_secret_warning:
        "The GitHub org's plan has no deployment environments for private repositories.",
      members: [invite({ status: 'account_gone', can_resend: false })],
    }
    const { container } = renderPage(approved, { [`GET ${REPO_URL}`]: () => ({ body: view }) })
    expect(await screen.findByText('An earlier attempt left a repository behind.')).toBeVisible()
    expect(screen.getByText("Any branch can read this team's deploy credential.")).toBeVisible()
    expect(screen.getByText(/has no deployment environments/)).toBeVisible()
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('says plainly when a resend is refused', async () => {
    const user = userEvent.setup()
    renderPage(
      approved,
      {
        [`GET ${REPO_URL}`]: () => ({ body: READY }),
        [`POST ${REPO_URL}/members/user-1/resend`]: () => problem(429, 'resend_limit'),
      },
      'team',
    )
    await user.click(await screen.findByRole('button', { name: 'Actions for Maya Cohen' }))
    await user.click(await screen.findByRole('menuitem', { name: 'Resend GitHub invitation' }))
    expect(await screen.findByText('resend_limit')).toHaveAttribute('role', 'alert')
  })

  it('a failed creation shows why and lets the leader try again', async () => {
    const { container } = renderPage(approved, {
      [`GET ${REPO_URL}`]: () => ({
        body: repository({
          stage: 'failed',
          environment_state: 'failed',
          error: "GitHub didn't answer while trying to create the repository. Trying again.",
          missing_usernames: [],
        }),
      }),
    })
    expect(await screen.findByText("We couldn't finish creating your repository.")).toBeVisible()
    expect(screen.getByText(/GitHub didn't answer/)).toBeVisible()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeVisible()
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('waits for the hosting space, and is hidden before approval', async () => {
    renderPage(approved, {
      [`GET ${REPO_URL}`]: () => ({
        body: repository({ stage: 'waiting_for_environment', can_create: false }),
      }),
    })
    expect(await screen.findByText(/setting up your team's hosting space/)).toBeVisible()
  })

  it('says the same day as the Hosting section when hosting is scheduled (#8)', async () => {
    renderPage(approved, {
      [`GET ${REPO_URL}`]: () => ({
        body: repository({ stage: 'waiting_for_environment', can_create: false }),
      }),
      'GET /api/team-close/teams/team-1': () => ({
        body: {
          team_id: 'team-1',
          environment_state: 'approved',
          scheduled_for: '2030-03-07T18:00:00Z',
          closed: false,
          policy_enabled: true,
          closes_at: '2030-03-14T20:00:00Z',
          finished_at: null,
          repository: { state: 'none' },
          app: { state: 'none' },
          database: { state: 'none' },
          steps: [],
        },
      }),
    })
    const repo = within(
      (await screen.findByRole('heading', { name: 'Repository' })).closest(
        'section',
      ) as HTMLElement,
    )
    expect(
      await repo.findByText(/set up your team's hosting space and database on 7 March 2030/),
    ).toBeVisible()
    expect(screen.queryByText(/setting up your team's hosting space/)).toBeNull()
  })

  it('is not on the page of a team that is not approved', async () => {
    renderPage(makeTeam())
    expect(await screen.findByRole('heading', { name: 'Lamplight', level: 1 })).toBeVisible()
    expect(screen.queryByRole('heading', { name: 'Repository' })).toBeNull()
  })
})

describe('polling', () => {
  it('polls fast while creating, slowly while invitations are open, else not', () => {
    expect(refetchEvery(repository({ stage: 'creating' }))).toBe(3_000)
    expect(refetchEvery(READY)).toBe(false)
    const open = { ...READY, members: [invite({ status: 'pending' })] }
    expect(refetchEvery(open)).toBe(30_000)
    expect(refetchEvery(undefined)).toBe(false)
  })
})
