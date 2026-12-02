import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { applyRouteGuards } from '../../../app/auth/guards'
import { callTo, signedIn, stubApi, type Reply } from '../../../app/auth/testing'
import { axePage } from '../../../test/axe'
import {
  CHROMEBOOK,
  DANIEL_GITHUB,
  makeAnswers,
  makeIntake,
  makeMemberIntake,
  makeProject,
} from '../../intake/testing'
import type { Team } from '../../teams/api'
import { DANIEL, LEADER, makeTeam, memberView } from '../../teams/testing'
import { routes } from '../routes'

/**
 * The Team tab's intake (E05.S1, INT-01, INT-03, audit E-12): the project summary and your own
 * intake in "Intake and project"; everyone's status in the members table, with their answers
 * one click away for the leader and event managers. (Moved from intake.test.tsx with the
 * section's redesign.)
 */

afterEach(() => {
  vi.unstubAllGlobals()
})

type Handler = (init?: RequestInit) => Reply

function renderTeamPage(team: Team, api: Record<string, Handler>) {
  const mock = stubApi(signedIn({ id: team.my_user_id }), {
    'GET /api/teams/team-1': () => ({ body: team }),
    'GET /api/teams/team-1/invites': () => ({ body: { invites: [], join_link: null } }),
    ...api,
  })
  const router = createMemoryRouter(applyRouteGuards(routes, []), {
    initialEntries: ['/teams/team-1?tab=team'],
  })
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

async function intakeSection() {
  const heading = await screen.findByRole('heading', { name: 'Intake and project', level: 2 })
  return within(heading.closest('section') as HTMLElement)
}

function row(name: string) {
  return within(
    screen.getByRole('rowheader', { name: new RegExp(name) }).closest('tr') as HTMLElement,
  )
}

const SUMMARY = 'A prayer-request app for our youth group.'
const NEEDS = 'Step-free access, please'

describe('team page intake', () => {
  it('the leader sees the summary, and everyone’s status in the members table', async () => {
    const user = userEvent.setup()
    const { container } = renderTeamPage(makeTeam(), {
      'GET /api/intake/teams/team-1/project': () => ({
        body: makeProject({ summary: SUMMARY, can_edit: true }),
      }),
      'GET /api/intake/teams/team-1/me': () => ({
        body: makeIntake({ is_leader: true, is_builder: false }),
      }),
      'GET /api/intake/teams/team-1/members': () => ({
        body: {
          team_id: 'team-1',
          viewer: 'leader',
          needs_visible: true,
          team_open: true,
          members: [
            makeMemberIntake({ user_id: LEADER.user_id, display_name: 'Lina Haddad' }),
            makeMemberIntake({
              status: 'complete',
              missing: [],
              answers: makeAnswers({ skill_level: 'never_built', roles: ['design'], needs: NEEDS }),
            }),
            makeMemberIntake({
              user_id: DANIEL.user_id,
              display_name: 'Daniel Saad',
              is_builder: true,
              status: 'complete',
              missing: [],
              answers: makeAnswers({
                skill_level: 'experienced',
                roles: ['back_end'],
                device: CHROMEBOOK,
              }),
            }),
          ],
          counts: { complete: 2, in_progress: 0, not_started: 1, device_flags: 1 },
        },
      }),
    })
    const section = await intakeSection()
    expect(await section.findByText(SUMMARY)).toBeVisible()
    expect(section.getByRole('link', { name: 'Change the project summary' })).toHaveAttribute(
      'href',
      '/teams/team-1/intake?step=project',
    )
    expect(section.getByRole('link', { name: 'Start your intake' })).toBeVisible()
    // Not listed a second time here: it's in the members table.
    expect(section.queryByTestId('team-intake-status')).toBeNull()
    expect(await screen.findByText('2 of 3 intakes done · 1 laptop needs a plan')).toBeVisible()
    expect(row('Daniel Saad').getByText('Laptop not supported')).toBeVisible()
    expect(row('Maya Cohen').getByText('Done')).toBeVisible()
    expect(screen.getByText(/Support needs are private/)).toBeVisible()
    // Needs are behind "See intake answers", in a drawer.
    expect(screen.queryByText(NEEDS)).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Actions for Maya Cohen' }))
    await user.click(await screen.findByRole('menuitem', { name: 'See intake answers' }))
    const drawer = await screen.findByRole('dialog', { name: 'Maya Cohen' })
    expect(within(drawer).getByText(NEEDS)).toBeVisible()
    expect((await axePage(container)).violations).toEqual([])
  })

  it('a member sees the summary and their own status, never the team’s answers', async () => {
    const { mock, container } = renderTeamPage(memberView(), {
      'GET /api/intake/teams/team-1/project': () => ({ body: makeProject({ summary: SUMMARY }) }),
      'GET /api/intake/teams/team-1/me': () => ({
        body: makeIntake({
          answers: {
            skill_level: 'never_built',
            roles: ['design'],
            device: CHROMEBOOK,
            github: DANIEL_GITHUB,
          },
        }),
      }),
    })
    expect(await screen.findByText(SUMMARY)).toBeVisible()
    const mine = await screen.findByTestId('my-intake')
    expect(within(mine).getByText('Done')).toBeVisible()
    expect(within(mine).getByTestId('device-flag')).toHaveTextContent(
      'Creator won’t run on this device.',
    )
    expect(within(mine).getByRole('link', { name: 'Change your answers' })).toBeVisible()
    expect(screen.queryByRole('link', { name: /project summary/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: /Intake/ })).toBeNull()
    expect(callTo(mock, '/api/intake/teams/team-1/members').count).toBe(0)
    expect((await axePage(container)).violations).toEqual([])
  })

  it('an event manager sees everyone’s status but has no intake of their own', async () => {
    const viewer = makeTeam({
      my_user_id: 'user-sam',
      my_role: 'viewer',
      permissions: { manage: false, edit_own_flag: false, leave: false, changes_open: true },
    })
    const { mock } = renderTeamPage(viewer, {
      'GET /api/intake/teams/team-1/project': () => ({ body: makeProject() }),
      'GET /api/intake/teams/team-1/members': () => ({
        body: {
          team_id: 'team-1',
          viewer: 'manager',
          needs_visible: true,
          team_open: true,
          members: [makeMemberIntake()],
          counts: { complete: 0, in_progress: 0, not_started: 1, device_flags: 0 },
        },
      }),
    })
    expect(await screen.findByText('0 of 1 intakes done')).toBeVisible()
    expect(screen.getByText('Your team leader hasn’t added a project summary yet.')).toBeVisible()
    expect(screen.queryByTestId('my-intake')).not.toBeInTheDocument()
    expect(callTo(mock, '/api/intake/teams/team-1/me').count).toBe(0)
  })

  it('on a team that is no longer taking part, the leader sees that needs are for event managers only', async () => {
    const user = userEvent.setup()
    // A rejected team behaves like a pending one; only a closed team (withdrawn) hides needs.
    // This only follows what the intake API says.
    renderTeamPage(makeTeam({ status: 'approved' }), {
      'GET /api/intake/teams/team-1/project': () => ({ body: makeProject() }),
      'GET /api/intake/teams/team-1/me': () => ({
        body: makeIntake({ is_leader: true, editable: false, closed_because: 'team_not_open' }),
      }),
      'GET /api/intake/teams/team-1/members': () => ({
        body: {
          team_id: 'team-1',
          viewer: 'leader',
          needs_visible: false,
          team_open: false,
          members: [
            makeMemberIntake({ answers: makeAnswers({ needs: null, needs_hidden: true }) }),
          ],
          counts: { complete: 0, in_progress: 1, not_started: 0, device_flags: 0 },
        },
      }),
    })
    expect(
      await screen.findByText(/Your team is no longer taking part, so only the event managers/),
    ).toBeVisible()
    expect(screen.getByRole('link', { name: 'See your answers' })).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Actions for Maya Cohen' }))
    await user.click(await screen.findByRole('menuitem', { name: 'See intake answers' }))
    expect(await screen.findByText('Only the event managers can see this now')).toBeVisible()
  })

  it('on a team that is no longer taking part, a manager is told who can still see needs', async () => {
    const viewer = makeTeam({
      my_user_id: 'user-sam',
      my_role: 'viewer',
      permissions: { manage: false, edit_own_flag: false, leave: false, changes_open: false },
    })
    renderTeamPage(viewer, {
      'GET /api/intake/teams/team-1/project': () => ({ body: makeProject() }),
      'GET /api/intake/teams/team-1/members': () => ({
        body: {
          team_id: 'team-1',
          viewer: 'manager',
          needs_visible: true,
          team_open: false,
          members: [
            makeMemberIntake({
              is_builder: true,
              attention: ['github_username'],
              answers: makeAnswers({
                github: { ...DANIEL_GITHUB, verified: false, state: 'unchecked', user_id: null },
              }),
            }),
          ],
          counts: { complete: 0, in_progress: 1, not_started: 0, device_flags: 0 },
        },
      }),
    })
    expect(
      await screen.findByText(
        /This team is no longer taking part, so only the member and the event managers/,
      ),
    ).toBeVisible()
    expect(screen.queryByText(/Your team is no longer/)).not.toBeInTheDocument()
    expect(screen.getByText('GitHub not verified')).toBeVisible()
  })

  it('an event manager who is also on the team gets the manager view', async () => {
    renderTeamPage(memberView(), {
      'GET /api/intake/teams/team-1/project': () => ({ body: makeProject() }),
      'GET /api/intake/teams/team-1/me': () => ({ body: makeIntake({ viewer: 'manager' }) }),
      'GET /api/intake/teams/team-1/members': () => ({
        body: {
          team_id: 'team-1',
          viewer: 'manager',
          needs_visible: true,
          team_open: true,
          members: [makeMemberIntake()],
          counts: { complete: 0, in_progress: 0, not_started: 1, device_flags: 0 },
        },
      }),
    })
    expect(await screen.findByText('0 of 1 intakes done')).toBeVisible()
    expect(screen.getByTestId('my-intake')).toBeVisible()
  })

  it('is hidden on a withdrawn team', async () => {
    renderTeamPage(makeTeam({ status: 'withdrawn', members: [] }), {})
    await screen.findByText('This team was withdrawn.')
    expect(screen.queryByRole('heading', { name: 'Intake and project' })).not.toBeInTheDocument()
  })
})
