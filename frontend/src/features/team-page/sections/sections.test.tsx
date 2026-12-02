import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { applyRouteGuards } from '../../../app/auth/guards'
import { callTo, signedIn, stubApi, type Reply } from '../../../app/auth/testing'
import { toast } from '../../../components/ui/toast'
import { axePage } from '../../../test/axe'
import { makeIntake, makeMemberIntake } from '../../intake/testing'
import type { Team } from '../../teams/api'
import { DANIEL, LEADER, MAYA, makeInvites, makeTeam, memberView } from '../../teams/testing'
import { routes } from '../routes'
import { section as quickStart } from './quick-start'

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
    { initialEntries: ['/teams/team-1?tab=team'] },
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
  const row = screen.getByRole('rowheader', { name: new RegExp(name) }).closest('tr')
  if (!row) throw new Error(`no row for ${name}`)
  return within(row)
}

/** Open a row's "…" menu and choose an action. */
async function rowAction(user: ReturnType<typeof userEvent.setup>, name: string, action: string) {
  await user.click(screen.getByRole('button', { name: `Actions for ${name}` }))
  await user.click(await screen.findByRole('menuitem', { name: action }))
}

async function menuItems(user: ReturnType<typeof userEvent.setup>, name: string) {
  await user.click(screen.getByRole('button', { name: `Actions for ${name}` }))
  const items = (await screen.findAllByRole('menuitem')).map((i) => i.textContent)
  await user.keyboard('{Escape}')
  return items
}

describe('members table (Team tab)', () => {
  it('lists members with their roles, in one table', async () => {
    const { container } = renderTeam(memberView())
    expect(await screen.findByRole('heading', { name: 'Lamplight', level: 1 })).toBeVisible()
    expect(screen.getByText('Waiting for approval')).toBeVisible()
    const table = await screen.findByRole('table', { name: 'Team members' })
    expect(within(table).getAllByRole('rowheader')).toHaveLength(3)
    expect(rowOf(LEADER.display_name).getByText('Team leader')).toBeVisible()
    expect(rowOf(DANIEL.display_name).getByText('Builder')).toBeVisible()
    expect(rowOf(MAYA.display_name).getByText('Participant')).toBeVisible()
    expect(rowOf(MAYA.display_name).getByText('(you)')).toBeVisible()
    expect(screen.getByText('3 of 6 people · 1 builder')).toBeVisible()
    expect((await axePage(container)).violations).toEqual([])
  })

  it('a member changes only their own flag, and can leave', async () => {
    const user = userEvent.setup()
    const updated = memberView({
      members: [LEADER, { ...MAYA, is_builder: true }, DANIEL],
    })
    const { mock } = renderTeam(memberView(), {
      'PATCH /api/teams/team-1/members/user-1': () => ({ body: updated }),
    })
    await screen.findByRole('table', { name: 'Team members' })
    expect(screen.getAllByRole('checkbox')).toHaveLength(1)
    // Only your own row has actions: leaving.
    expect(screen.queryByRole('button', { name: `Actions for ${DANIEL.display_name}` })).toBeNull()
    expect(await menuItems(user, MAYA.display_name)).toEqual(['Leave team'])
    // Leader-only parts are hidden, tabs included.
    expect(screen.queryByRole('button', { name: 'Invite teammate' })).not.toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: 'Settings' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('checkbox', { name: "I'll build with Creator" }))
    await vi.waitFor(() => {
      expect(rowOf(MAYA.display_name).getByText('Builder')).toBeVisible()
    })
    expect(callTo(mock, '/api/teams/team-1/members/user-1').body).toEqual({ is_builder: true })
  })

  it('a member who leaves goes back to their teams', async () => {
    const user = userEvent.setup()
    const left = vi.spyOn(toast, 'success')
    const { router } = renderTeam(memberView(), {
      'DELETE /api/teams/team-1/members/user-1': () => ({
        body: { team_id: 'team-1', user_id: 'user-1', join_link: null },
      }),
    })
    await screen.findByRole('table', { name: 'Team members' })
    await rowAction(user, MAYA.display_name, 'Leave team')
    const dialog = await screen.findByRole('dialog', { name: 'Leave this team?' })
    await user.click(within(dialog).getByRole('button', { name: 'Leave team' }))
    await vi.waitFor(() => {
      expect(router.state.location.pathname).toBe('/teams')
    })
    // It says so (#16).
    expect(left).toHaveBeenCalledWith('You left Lamplight', {
      description: 'To come back, ask the team leader to invite you again.',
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
    await screen.findByRole('table', { name: 'Team members' })
    await rowAction(user, MAYA.display_name, 'Remove from team')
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
    await screen.findByRole('table', { name: 'Team members' })
    expect(screen.getAllByRole('checkbox')).toHaveLength(3)
    expect(await menuItems(user, MAYA.display_name)).toEqual(['Make leader', 'Remove from team'])
    // Your own row (the leader's) has nothing: you can't leave or remove yourself.
    expect(screen.queryByRole('button', { name: `Actions for ${LEADER.display_name}` })).toBeNull()

    // Cancelling a row's dialog puts focus back on that row's menu button.
    await rowAction(user, MAYA.display_name, 'Remove from team')
    await screen.findByRole('dialog', { name: 'Remove Maya Cohen from the team?' })
    await user.keyboard('{Escape}')
    await vi.waitFor(() => {
      expect(screen.getByRole('button', { name: `Actions for ${MAYA.display_name}` })).toHaveFocus()
    })

    await rowAction(user, MAYA.display_name, 'Make leader')
    const dialog = await screen.findByRole('dialog', {
      name: 'Make Maya Cohen the team leader?',
    })
    await user.click(within(dialog).getByRole('button', { name: 'Make leader' }))
    await vi.waitFor(() => {
      expect(screen.queryByRole('button', { name: 'Invite teammate' })).not.toBeInTheDocument()
    })
    expect(callTo(mock, '/api/teams/team-1/leader').body).toEqual({ user_id: MAYA.user_id })
  })

  it('refreshes intake statuses and the intake count after a member change (#1)', async () => {
    const user = userEvent.setup()
    let builder = false
    const intakes = () => ({
      team_id: 'team-1',
      viewer: 'leader',
      needs_visible: true,
      team_open: true,
      members: [
        makeMemberIntake({ user_id: LEADER.user_id, display_name: LEADER.display_name }),
        // A builder has more steps (laptop, GitHub), so "Done" goes back to "Started".
        makeMemberIntake({
          is_builder: builder,
          status: builder ? 'in_progress' : 'complete',
          missing: builder ? ['device'] : [],
        }),
      ],
      counts: {
        complete: builder ? 0 : 1,
        in_progress: builder ? 1 : 0,
        not_started: 1,
        device_flags: 0,
      },
    })
    const { mock } = renderTeam(makeTeam(), {
      'GET /api/intake/teams/team-1/me': () => ({
        body: makeIntake({ is_leader: true, is_builder: false }),
      }),
      'GET /api/intake/teams/team-1/members': () => ({ body: intakes() }),
      'PATCH /api/teams/team-1/members/user-1': () => {
        builder = true
        return { body: makeTeam({ members: [LEADER, { ...MAYA, is_builder: true }, DANIEL] }) }
      },
    })
    expect(await screen.findByText('1 of 2 intakes done')).toBeVisible()
    expect(rowOf(MAYA.display_name).getByText('Done')).toBeVisible()
    await user.click(
      screen.getByRole('checkbox', { name: `${MAYA.display_name} will build with Creator` }),
    )
    expect(await screen.findByText('0 of 2 intakes done')).toBeVisible()
    expect(rowOf(MAYA.display_name).getByText('Started')).toBeVisible()
    expect(callTo(mock, '/api/intake/teams/team-1/members').count).toBe(2)
  })

  it('a rejected team’s leader can’t open the invite dialog, and is told why (#3)', async () => {
    renderTeam(makeTeam({ status: 'rejected', decision_reason: 'Not a real team, sorry.' }))
    await screen.findByRole('table', { name: 'Team members' })
    expect(screen.queryByRole('button', { name: 'Invite teammate' })).not.toBeInTheDocument()
    expect(
      screen.getByText(/Your team wasn't approved, so you can't invite anyone new/),
    ).toBeVisible()
    expect(screen.queryByText(/Ask the team leader/)).not.toBeInTheDocument()
  })

  it('after the event starts, nobody can change flags or invite', async () => {
    renderTeam(
      makeTeam({
        permissions: { manage: true, edit_own_flag: false, leave: false, changes_open: false },
      }),
    )
    await screen.findByRole('table', { name: 'Team members' })
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Invite teammate' })).not.toBeInTheDocument()
    // The leader can still hand over until the event ends (#9), but not remove anyone.
    expect(await menuItems(userEvent.setup(), MAYA.display_name)).toEqual(['Make leader'])
    expect(screen.getByText(/The event has started, so you can't invite anyone new/)).toBeVisible()
  })
})

describe('handing over after the event ends (#9)', () => {
  it('offers no Make leader once the event has ended', async () => {
    const team = makeTeam({
      permissions: { manage: true, edit_own_flag: false, leave: false, changes_open: false },
    })
    renderTeam({ ...team, event: { ...team.event, ends_at: '2020-01-01T00:00:00Z' } })
    await screen.findByRole('table', { name: 'Team members' })
    expect(screen.queryByRole('button', { name: `Actions for ${MAYA.display_name}` })).toBeNull()
  })
})

describe('invite teammate (leader)', () => {
  it('shows email invites as Pending rows, sends one from the dialog, cancels one', async () => {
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
      'DELETE /api/teams/team-1/invites/inv-1': () => ({ body: makeInvites({ invites: [] }) }),
    })
    const grace = await screen.findByRole('rowheader', { name: /grace@example.org/ })
    expect(within(grace).getByText('Pending')).toBeVisible()
    expect((await axePage(container)).violations).toEqual([])

    await user.click(screen.getByRole('button', { name: 'Invite teammate' }))
    const dialog = await screen.findByRole('dialog', { name: 'Invite a teammate' })
    expect(dialog).toHaveTextContent('Your team has 3 of 6 places filled.')
    await user.click(within(dialog).getByRole('button', { name: 'Send invite' }))
    expect(
      within(dialog).getByText('Add the email address of the person you want to invite.'),
    ).toBeVisible()
    await user.type(
      within(dialog).getByRole('textbox', { name: 'Email address' }),
      'sam@example.org',
    )
    await user.click(within(dialog).getByRole('button', { name: 'Send invite' }))
    expect(await within(dialog).findByText('Invite sent to sam@example.org.')).toBeVisible()
    // Call 0 is the GET of the open invites; call 1 is the POST.
    expect(callTo(mock, '/api/teams/team-1/invites', 1).body).toEqual({
      email: 'sam@example.org',
    })
    await user.keyboard('{Escape}')

    await rowAction(user, 'grace@example.org', 'Cancel invite')
    await vi.waitFor(() => {
      expect(screen.queryByRole('rowheader', { name: /grace@example.org/ })).toBeNull()
    })
  })

  it('makes a join link and shows it once, to copy', async () => {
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
    await user.click(await screen.findByRole('button', { name: 'Invite teammate' }))
    const dialog = await screen.findByRole('dialog', { name: 'Invite a teammate' })
    await user.click(within(dialog).getByRole('tab', { name: 'With a link' }))
    await user.click(within(dialog).getByRole('button', { name: 'Make a join link' }))
    expect(
      await within(dialog).findByRole('textbox', { name: "Your team's join link" }),
    ).toHaveValue(link.url)
    expect(within(dialog).getByRole('button', { name: 'Copy link' })).toBeVisible()
    expect(within(dialog).getByRole('button', { name: 'Make a new link' })).toBeVisible()
  })

  it('says a link exists without showing it again', async () => {
    const user = userEvent.setup()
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
    await screen.findByRole('rowheader', { name: /grace@example.org/ })
    await user.click(screen.getByRole('button', { name: 'Invite teammate' }))
    const dialog = await screen.findByRole('dialog', { name: 'Invite a teammate' })
    await user.click(within(dialog).getByRole('tab', { name: 'With a link' }))
    expect(within(dialog).getByText(/We only show it once, when it's made/)).toBeVisible()
    expect(
      within(dialog).queryByRole('textbox', { name: "Your team's join link" }),
    ).not.toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Turn off the link' })).toBeVisible()
  })

  it('withdraws the team after confirming (Settings tab)', async () => {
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
    await user.click(await screen.findByRole('tab', { name: 'Settings' }))
    await user.click(await screen.findByRole('button', { name: 'Withdraw team' }))
    const dialog = await screen.findByRole('dialog', { name: 'Withdraw Lamplight?' })
    await user.click(within(dialog).getByRole('button', { name: 'Withdraw team' }))
    await vi.waitFor(() => {
      expect(screen.getByText('This team was withdrawn.')).toBeVisible()
    })
    expect(screen.getByText('Withdrawn')).toBeVisible()
    expect(callTo(mock, '/api/teams/team-1/withdraw').count).toBe(1)
  })
})

describe('team page states', () => {
  it('a withdrawn team has no Getting started guide (#5)', () => {
    expect(quickStart.visible?.(makeTeam())).toBe(true)
    expect(quickStart.visible?.(makeTeam({ status: 'withdrawn' }))).toBe(false)
  })

  it('says plainly when the team is not found', async () => {
    renderTeam(makeTeam(), {
      'GET /api/teams/team-1': () => ({
        status: 404,
        body: { detail: { code: 'not_found', message: "We can't find that team." } },
      }),
    })
    expect(
      await screen.findByRole('heading', { name: "We can't find that team", level: 1 }),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Back to your teams' })).toHaveAttribute(
      'href',
      '/teams',
    )
  })
})
