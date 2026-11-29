import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { applyRouteGuards } from '../../../app/auth/guards'
import { callTo, signedIn, stubApi, type Reply } from '../../../app/auth/testing'
import { axePage } from '../../../test/axe'
import type { Team } from '../../teams/api'
import { DANIEL, LEADER, MAYA, makeInvites, makeTeam, memberView } from '../../teams/testing'
import { routes } from '../routes'

afterEach(() => {
  vi.unstubAllGlobals()
})

function renderTeam(team: Team, api: Record<string, (init?: RequestInit) => Reply> = {}) {
  const mock = stubApi(signedIn({ id: team.my_user_id }), {
    'GET /api/teams/team-1': () => ({ body: team }),
    'GET /api/teams/team-1/invites': () => ({ body: makeInvites() }),
    ...api,
  })
  const router = createMemoryRouter(
    [...applyRouteGuards(routes, []), { path: 'teams', element: <h1>Your teams</h1> }],
    { initialEntries: ['/teams/team-1'] },
  )
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <main>
        <RouterProvider router={router} />
      </main>
    </QueryClientProvider>,
  )
  return { mock, router, ...view }
}

function rowOf(name: string) {
  const item = screen.getByText(name).closest('li')
  if (!item) throw new Error(`no row for ${name}`)
  return within(item)
}

describe('members section', () => {
  it('lists members with their roles', async () => {
    renderTeam(memberView())
    expect(await screen.findByRole('heading', { name: 'Lamplight', level: 1 })).toBeVisible()
    expect(screen.getByText('Waiting for approval')).toBeVisible()
    const list = screen.getByRole('list', { name: 'Team members' })
    expect(within(list).getAllByRole('listitem')).toHaveLength(3)
    expect(rowOf(LEADER.display_name).getByText('Team leader')).toBeVisible()
    expect(rowOf(DANIEL.display_name).getByText('Builder')).toBeVisible()
    expect(rowOf(MAYA.display_name).getByText('Participant')).toBeVisible()
    expect(rowOf(MAYA.display_name).getByText('(you)')).toBeVisible()
  })

  it('a member changes only their own flag, and can leave', async () => {
    const user = userEvent.setup()
    const updated = memberView({
      members: [LEADER, { ...MAYA, is_builder: true }, DANIEL],
    })
    const { mock, container } = renderTeam(memberView(), {
      'PATCH /api/teams/team-1/members/user-1': () => ({ body: updated }),
    })
    await screen.findByRole('list', { name: 'Team members' })
    expect(screen.getAllByRole('checkbox')).toHaveLength(1)
    expect(screen.queryByRole('button', { name: /Remove/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Make leader/ })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Leave team' })).toBeVisible()
    // Leader-only sections are hidden, headings included.
    expect(screen.queryByRole('heading', { name: 'Invite people' })).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Withdraw your team' })).not.toBeInTheDocument()
    expect((await axePage(container)).violations).toEqual([])

    await user.click(screen.getByRole('checkbox', { name: "I'll build with Claude Code" }))
    await vi.waitFor(() => {
      expect(rowOf(MAYA.display_name).getByText('Builder')).toBeVisible()
    })
    expect(callTo(mock, '/api/teams/team-1/members/user-1').body).toEqual({ is_builder: true })
  })

  it('a member who leaves goes back to their teams', async () => {
    const user = userEvent.setup()
    const { router } = renderTeam(memberView(), {
      'DELETE /api/teams/team-1/members/user-1': () => ({
        body: { team_id: 'team-1', user_id: 'user-1', join_link: null },
      }),
    })
    await user.click(await screen.findByRole('button', { name: 'Leave team' }))
    const dialog = await screen.findByRole('dialog', { name: 'Leave this team?' })
    await user.click(within(dialog).getByRole('button', { name: 'Leave team' }))
    await vi.waitFor(() => {
      expect(router.state.location.pathname).toBe('/teams')
    })
  })

  it('removing someone replaces the join link and shows the new one', async () => {
    const user = userEvent.setup()
    const newLink = {
      id: 'link-2',
      created_at: '2030-01-04T10:00:00Z',
      expires_at: '2030-01-11T10:00:00Z',
      expired: false,
    }
    let removed = false
    const { mock } = renderTeam(makeTeam(), {
      'GET /api/teams/team-1': () => ({
        body: removed ? makeTeam({ members: [LEADER, DANIEL] }) : makeTeam(),
      }),
      'GET /api/teams/team-1/invites': () => ({
        body: makeInvites({
          join_link: removed
            ? newLink
            : { ...newLink, id: 'link-1', created_at: '2030-01-03T10:00:00Z' },
        }),
      }),
      'DELETE /api/teams/team-1/members/user-1': () => {
        removed = true
        return {
          body: {
            team_id: 'team-1',
            user_id: 'user-1',
            join_link: { ...newLink, url: 'http://127.0.0.1/join#token=new' },
          },
        }
      },
    })
    await user.click(await screen.findByRole('button', { name: 'Remove Maya Cohen' }))
    const dialog = await screen.findByRole('dialog', { name: 'Remove Maya Cohen from the team?' })
    expect(dialog).toHaveTextContent("we'll replace it so they can't use it to come back")
    await user.click(within(dialog).getByRole('button', { name: 'Remove' }))
    expect(await screen.findByTestId('join-link-replaced')).toHaveTextContent(
      'Your old join link stopped working when you removed someone',
    )
    expect(screen.getByRole('textbox', { name: "Your team's join link" })).toHaveValue(
      'http://127.0.0.1/join#token=new',
    )
    expect(callTo(mock, '/api/teams/team-1/members/user-1').body).toBeUndefined()
  })

  it('the leader can change anyone’s flag, remove people and hand over', async () => {
    const user = userEvent.setup()
    const handedOver = makeTeam({
      leader_user_id: MAYA.user_id,
      members: [{ ...MAYA, role: 'leader' }, { ...LEADER, role: 'member' }, DANIEL],
      my_role: 'member',
      permissions: { manage: false, edit_own_flag: true, leave: true, changes_open: true },
    })
    const { mock } = renderTeam(makeTeam(), {
      'POST /api/teams/team-1/leader': () => ({ body: handedOver }),
    })
    await screen.findByRole('list', { name: 'Team members' })
    expect(screen.getAllByRole('checkbox')).toHaveLength(3)
    expect(screen.getByRole('button', { name: 'Remove Maya Cohen' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Make leader: Daniel Saad' })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Leave team' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Make leader: Maya Cohen' }))
    const dialog = await screen.findByRole('dialog', {
      name: 'Make Maya Cohen the team leader?',
    })
    await user.click(within(dialog).getByRole('button', { name: 'Make leader' }))
    await vi.waitFor(() => {
      expect(screen.queryByRole('heading', { name: 'Invite people' })).not.toBeInTheDocument()
    })
    expect(callTo(mock, '/api/teams/team-1/leader').body).toEqual({ user_id: MAYA.user_id })
  })

  it('after the event starts, nobody can change flags', async () => {
    renderTeam(
      memberView({
        permissions: { manage: false, edit_own_flag: false, leave: false, changes_open: false },
      }),
    )
    await screen.findByRole('list', { name: 'Team members' })
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
  })
})

describe('invite section (leader)', () => {
  it('sends an email invite and lists open invites', async () => {
    const user = userEvent.setup()
    const { mock, container } = renderTeam(makeTeam(), {
      'POST /api/teams/team-1/invites': () => ({
        status: 201,
        body: {
          id: 'inv-2',
          email: 'sam@example.org',
          created_at: '2030-01-03T10:00:00Z',
          expires_at: '2030-01-10T10:00:00Z',
        },
      }),
    })
    const invites = await screen.findByRole('list', { name: 'Open invites' })
    expect(within(invites).getByText('grace@example.org')).toBeVisible()
    expect((await axePage(container)).violations).toEqual([])

    await user.click(screen.getByRole('button', { name: 'Send invite' }))
    expect(
      screen.getByText('Add the email address of the person you want to invite.'),
    ).toBeVisible()
    await user.type(screen.getByRole('textbox', { name: 'Email address' }), 'sam@example.org')
    await user.click(screen.getByRole('button', { name: 'Send invite' }))
    expect(await screen.findByText('Invite sent to sam@example.org.')).toBeVisible()
    // Call 0 is the GET of the open invites; call 1 is the POST.
    expect(callTo(mock, '/api/teams/team-1/invites', 1).body).toEqual({
      email: 'sam@example.org',
    })
  })

  it('makes a join link and shows it once', async () => {
    const user = userEvent.setup()
    const link = {
      id: 'link-1',
      created_at: '2030-01-03T10:00:00Z',
      expires_at: '2030-01-10T10:00:00Z',
      expired: false,
      url: 'http://127.0.0.1/join#token=abc',
    }
    renderTeam(makeTeam(), {
      'POST /api/teams/team-1/join-link': () => ({ status: 201, body: link }),
    })
    await user.click(await screen.findByRole('button', { name: 'Make a join link' }))
    expect(await screen.findByRole('textbox', { name: "Your team's join link" })).toHaveValue(
      link.url,
    )
    expect(screen.getByRole('button', { name: 'Copy link' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Make a new link' })).toBeVisible()
  })

  it('says a link exists without showing it again', async () => {
    renderTeam(makeTeam(), {
      'GET /api/teams/team-1/invites': () => ({
        body: makeInvites({
          join_link: {
            id: 'link-1',
            created_at: '2030-01-03T10:00:00Z',
            expires_at: '2030-01-10T10:00:00Z',
            expired: false,
          },
        }),
      }),
    })
    expect(await screen.findByText(/We only show it once, when it's made/)).toBeVisible()
    expect(screen.queryByRole('textbox', { name: "Your team's join link" })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Turn off the link' })).toBeVisible()
  })

  it('withdraws the team after confirming', async () => {
    const user = userEvent.setup()
    const withdrawn = makeTeam({
      status: 'withdrawn',
      members: [],
      withdrawn_at: '2030-01-04T10:00:00Z',
      permissions: { manage: false, edit_own_flag: false, leave: false, changes_open: false },
    })
    const { mock } = renderTeam(makeTeam(), {
      'POST /api/teams/team-1/withdraw': () => ({ body: withdrawn }),
    })
    await user.click(await screen.findByRole('button', { name: 'Withdraw team' }))
    const dialog = await screen.findByRole('dialog', { name: 'Withdraw Lamplight?' })
    await user.click(within(dialog).getByRole('button', { name: 'Withdraw team' }))
    expect(await screen.findByText('This team was withdrawn.')).toBeVisible()
    expect(screen.getByText('Withdrawn')).toBeVisible()
    expect(callTo(mock, '/api/teams/team-1/withdraw').count).toBe(1)
  })
})

describe('team page states', () => {
  it('says plainly when the team is not found', async () => {
    renderTeam(makeTeam(), {
      'GET /api/teams/team-1': () => ({
        status: 404,
        body: { detail: { code: 'not_found', message: "We can't find that team." } },
      }),
    })
    expect(
      await screen.findByRole('heading', { name: "We can't find that team" }),
    ).toBeInTheDocument()
  })
})
