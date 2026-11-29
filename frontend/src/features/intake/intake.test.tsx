import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { applyRouteGuards } from '../../app/auth/guards'
import { callTo, problem, signedIn, stubApi, type Reply } from '../../app/auth/testing'
import { axePage } from '../../test/axe'
import { routes as teamPageRoutes } from '../team-page/routes'
import type { Team } from '../teams/api'
import { DANIEL, LEADER, MAYA, makeTeam, memberView } from '../teams/testing'
import type { MyIntake } from './api'
import { routes } from './routes'
import {
  applyPatch,
  CHROMEBOOK,
  DEVICES,
  MAC,
  makeAnswers,
  makeIntake,
  makeMemberIntake,
  makeProject,
} from './testing'

afterEach(() => {
  vi.unstubAllGlobals()
})

type Handler = (init?: RequestInit) => Reply

function renderAt(
  path: string,
  api: Record<string, Handler>,
  { userId = MAYA.user_id }: { userId?: string } = {},
) {
  const mock = stubApi(signedIn({ id: userId }), {
    'GET /api/intake/devices': () => ({ body: DEVICES }),
    ...api,
  })
  const router = createMemoryRouter(
    [
      ...applyRouteGuards([...routes, ...teamPageRoutes], []),
      { path: 'teams', element: <h1>Your teams</h1> },
    ],
    { initialEntries: [path] },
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

/** An intake API that remembers what was saved, like the real one. */
function intakeApi(start: MyIntake) {
  let current = start
  return {
    get current() {
      return current
    },
    handlers: {
      'GET /api/intake/teams/team-1/me': () => ({ body: current }),
      'PATCH /api/intake/teams/team-1/me': (init?: RequestInit) => {
        current = applyPatch(current, JSON.parse(init?.body as string) as Record<string, unknown>)
        return { body: current }
      },
    } satisfies Record<string, Handler>,
  }
}

const WIZARD = '/teams/team-1/intake'

describe('intake wizard', () => {
  it('a builder fills every step, saving as they go, and sees the device flag', async () => {
    const user = userEvent.setup()
    const api = intakeApi(makeIntake())
    const { mock, container } = renderAt(WIZARD, api.handlers)

    // Step 1: experience. Continuing without an answer says what to do.
    expect(await screen.findByText('Step 1 of 5: Your experience')).toBeVisible()
    expect((await axePage(container)).violations).toEqual([])
    await user.click(screen.getByRole('button', { name: 'Save and continue' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Pick the one that fits you best')
    expect(callTo(mock, '/api/intake/teams/team-1/me').count).toBe(1) // only the GET
    await user.click(screen.getByRole('radio', { name: /I’ve built a little/ }))
    await user.click(screen.getByRole('button', { name: 'Save and continue' }))

    // Step 2: roles. The heading takes focus for screen readers.
    const rolesHeading = await screen.findByRole('heading', { name: 'What you’d like to do' })
    expect(rolesHeading).toHaveFocus()
    expect(callTo(mock, '/api/intake/teams/team-1/me', 1).body).toEqual({
      skill_level: 'some_experience',
    })
    await user.click(screen.getByRole('checkbox', { name: 'Design' }))
    await user.click(screen.getByRole('checkbox', { name: 'Content' }))
    expect((await axePage(container)).violations).toEqual([])
    await user.click(screen.getByRole('button', { name: 'Save and continue' }))

    // Step 3: laptop. A Chromebook is flagged before it's even saved.
    expect(await screen.findByText('Step 3 of 5: Your laptop')).toBeVisible()
    expect(callTo(mock, '/api/intake/teams/team-1/me', 2).body).toEqual({
      roles: ['design', 'content'],
    })
    await user.click(screen.getByRole('radio', { name: /Chromebook/ }))
    const flag = screen.getByTestId('device-flag')
    expect(flag).toHaveTextContent('Creator won’t run on this device.')
    expect(flag).toHaveTextContent('ask your event manager about a loan laptop')
    expect((await axePage(container)).violations).toEqual([])
    await user.click(screen.getByRole('button', { name: 'Save and continue' }))

    // Step 4: needs, with the privacy note.
    expect(await screen.findByText('Step 4 of 5: Anything we should know')).toBeVisible()
    expect(callTo(mock, '/api/intake/teams/team-1/me', 3).body).toEqual({ device_os: 'chromebook' })
    expect(
      screen.getByText('Only you, your team leader and the event managers can see this answer.'),
    ).toBeVisible()
    await user.type(
      screen.getByRole('textbox', { name: /anything we should know/ }),
      'Step-free access, please',
    )
    await user.click(screen.getByRole('button', { name: 'Save and continue' }))

    // Review: complete, with the flag still showing.
    expect(await screen.findByText('Your intake is complete. Thank you.')).toBeVisible()
    expect(callTo(mock, '/api/intake/teams/team-1/me', 4).body).toEqual({
      needs: 'Step-free access, please',
    })
    expect(screen.getByTestId('device-flag')).toBeVisible()
    expect(screen.getByText('Design, Content')).toBeVisible()
    expect((await axePage(container)).violations).toEqual([])
  })

  it('reopens at the first step still missing an answer (a second session)', async () => {
    const api = intakeApi(
      makeIntake({ answers: { skill_level: 'never_built', roles: ['design'] } }),
    )
    renderAt(WIZARD, api.handlers)
    expect(await screen.findByText('Step 3 of 5: Your laptop')).toBeVisible()
  })

  it('going back keeps what was saved, and an unchanged step is not saved again', async () => {
    const user = userEvent.setup()
    const api = intakeApi(
      makeIntake({ answers: { skill_level: 'never_built', roles: ['design'] } }),
    )
    const { mock } = renderAt(WIZARD, api.handlers)
    await user.click(await screen.findByRole('button', { name: 'Back' }))
    expect(await screen.findByRole('checkbox', { name: 'Design' })).toBeChecked()
    await user.click(screen.getByRole('button', { name: 'Save and continue' }))
    await screen.findByText('Step 3 of 5: Your laptop')
    expect(callTo(mock, '/api/intake/teams/team-1/me').count).toBe(1) // only the GET
  })

  it('participants may skip the laptop step, and their flag is gentler', async () => {
    const user = userEvent.setup()
    const api = intakeApi(
      makeIntake({
        is_builder: false,
        answers: { skill_level: 'experienced', roles: ['content'] },
      }),
    )
    const { mock } = renderAt(`${WIZARD}?step=device`, api.handlers)
    await user.click(await screen.findByRole('button', { name: 'Skip this step' }))
    expect(await screen.findByText('Step 4 of 5: Anything we should know')).toBeVisible()
    expect(callTo(mock, '/api/intake/teams/team-1/me').count).toBe(1)

    await user.click(screen.getByRole('button', { name: 'Back' }))
    await user.click(await screen.findByRole('radio', { name: /Chromebook/ }))
    expect(screen.getByTestId('device-flag')).toHaveTextContent('That’s fine for a participant.')
  })

  it('builders must pick a laptop', async () => {
    const user = userEvent.setup()
    const api = intakeApi(
      makeIntake({ answers: { skill_level: 'experienced', roles: ['content'] } }),
    )
    renderAt(WIZARD, api.handlers)
    await user.click(await screen.findByRole('button', { name: 'Save and continue' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Pick the laptop you’ll bring')
  })

  it('keeps the answer and explains when saving fails', async () => {
    const user = userEvent.setup()
    renderAt(WIZARD, {
      'GET /api/intake/teams/team-1/me': () => ({ body: makeIntake() }),
      'PATCH /api/intake/teams/team-1/me': () => ({
        status: 409,
        body: {
          detail: {
            code: 'intake_closed',
            message: 'Build Night Beirut has started, so answers can’t change any more.',
          },
        },
      }),
    })
    await user.click(await screen.findByRole('radio', { name: /I build apps or websites often/ }))
    await user.click(screen.getByRole('button', { name: 'Save and continue' }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('We couldn’t save this step.')
    expect(alert).toHaveTextContent('has started')
    expect(screen.getByRole('radio', { name: /I build apps or websites often/ })).toBeChecked()
  })

  it('the leader adds the project summary as the last step before the review', async () => {
    const user = userEvent.setup()
    const api = intakeApi(
      makeIntake({
        is_leader: true,
        answers: { skill_level: 'experienced', roles: ['back_end'], device: MAC },
      }),
    )
    let project = makeProject({ can_edit: true })
    const { mock } = renderAt(`${WIZARD}?step=project`, {
      ...api.handlers,
      'GET /api/intake/teams/team-1/project': () => ({ body: project }),
      'PUT /api/intake/teams/team-1/project': (init) => {
        const { summary } = JSON.parse(init?.body as string) as { summary: string }
        project = makeProject({ can_edit: true, summary, updated_at: '2030-01-05T10:00:00Z' })
        return { body: project }
      },
    })
    expect(await screen.findByText('Step 5 of 6: Your team’s project')).toBeVisible()
    await user.type(
      await screen.findByRole('textbox', { name: /What does your team plan to build/ }),
      '  A prayer-request app  ',
    )
    await user.click(screen.getByRole('button', { name: 'Save and continue' }))
    expect(await screen.findByText('Your intake is complete. Thank you.')).toBeVisible()
    expect(callTo(mock, '/api/intake/teams/team-1/project').body).toBeUndefined()
    const put = mock.mock.calls.find(([, init]) => init?.method === 'PUT')
    expect(JSON.parse(put?.[1]?.body as string)).toEqual({ summary: 'A prayer-request app' })
    expect(screen.getByText('A prayer-request app')).toBeVisible()
  })

  it('once the event starts, shows the answers without a way to change them', async () => {
    renderAt(WIZARD, {
      'GET /api/intake/teams/team-1/me': () => ({
        body: makeIntake({
          editable: false,
          closed_because: 'event_started',
          answers: { skill_level: 'never_built', roles: ['design'], device: CHROMEBOOK },
        }),
      }),
    })
    expect(
      await screen.findByText('Build Night Beirut has started, so your answers can’t change.'),
    ).toBeVisible()
    expect(screen.queryByRole('button', { name: /^Change/ })).not.toBeInTheDocument()
    expect(screen.queryByText(/Step \d of/)).not.toBeInTheDocument()
  })

  it('on a team that isn’t taking part, shows the answers read-only and says why', async () => {
    renderAt(WIZARD, {
      'GET /api/intake/teams/team-1/me': () => ({
        body: makeIntake({
          editable: false,
          closed_because: 'team_not_open',
          answers: { skill_level: 'never_built', roles: ['design'], needs: 'Quiet room' },
        }),
      }),
    })
    expect(
      await screen.findByText(
        'Your team isn’t taking part in Build Night Beirut right now, so your answers can’t change.',
      ),
    ).toBeVisible()
    expect(screen.getByText('Quiet room')).toBeVisible()
    expect(screen.queryByRole('button', { name: /^Change/ })).not.toBeInTheDocument()
  })

  it('asks again for a laptop that has left the list', async () => {
    const user = userEvent.setup()
    const retired = {
      ...CHROMEBOOK,
      id: 'retired-laptop',
      label: 'A device that’s no longer on our list',
      support: 'unknown' as const,
    }
    const start = makeIntake({
      is_builder: false,
      answers: { skill_level: 'experienced', roles: ['content'], device: retired },
    })
    const api = intakeApi({ ...start, status: 'in_progress', missing: ['device_os'] })
    const { mock } = renderAt(WIZARD, api.handlers)
    expect(await screen.findByText('Step 3 of 5: Your laptop')).toBeVisible()
    expect(await screen.findByText('Our list of laptops changed since you answered.')).toBeVisible()
    for (const radio of screen.getAllByRole('radio')) expect(radio).not.toBeChecked()
    // A participant may skip, which clears the old answer.
    await user.click(screen.getByRole('button', { name: 'Skip this step' }))
    await screen.findByText('Step 4 of 5: Anything we should know')
    expect(callTo(mock, '/api/intake/teams/team-1/me', 1).body).toEqual({ device_os: null })
  })

  it('someone not on the team is told how to get in', async () => {
    renderAt(WIZARD, { 'GET /api/intake/teams/team-1/me': () => problem(404, 'not_found') })
    expect(
      await screen.findByText('You’re not on this team, so there’s no intake to fill in.'),
    ).toBeVisible()
  })
})

describe('team page intake section', () => {
  function renderTeamPage(team: Team, api: Record<string, Handler>) {
    return renderAt(
      '/teams/team-1',
      {
        'GET /api/teams/team-1': () => ({ body: team }),
        'GET /api/teams/team-1/invites': () => ({ body: { invites: [], join_link: null } }),
        ...api,
      },
      { userId: team.my_user_id },
    )
  }

  const SUMMARY = 'A prayer-request app for our youth group.'
  const NEEDS = 'Step-free access, please'

  it('the leader sees the summary and everyone’s status, with laptops flagged', async () => {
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
    const section = within(
      (await screen.findByRole('heading', { name: 'Intake and project', level: 2 })).closest(
        'section',
      ) as HTMLElement,
    )
    expect(await section.findByText(SUMMARY)).toBeVisible()
    expect(section.getByRole('link', { name: 'Change the project summary' })).toHaveAttribute(
      'href',
      '/teams/team-1/intake?step=project',
    )
    expect(section.getByRole('link', { name: 'Start your intake' })).toBeVisible()
    expect(await section.findByText('2 of 3 done · 1 laptop needs a plan')).toBeVisible()
    const list = section.getByRole('list', { name: 'Intake status' })
    const daniel = within(within(list).getByText('Daniel Saad').closest('li') as HTMLElement)
    expect(daniel.getByText('Laptop not supported')).toBeVisible()
    // Needs are behind a disclosure, and labelled as private.
    const maya = within(within(list).getByText('Maya Cohen').closest('li') as HTMLElement)
    expect(maya.getByText(NEEDS)).not.toBeVisible()
    await user.click(maya.getByText('Maya Cohen'))
    expect(maya.getByText(NEEDS)).toBeVisible()
    expect(section.getByText(/Support needs are private/)).toBeVisible()
    expect((await axePage(container)).violations).toEqual([])
  })

  it('a member sees the summary and their own status, never the team’s answers', async () => {
    const { mock, container } = renderTeamPage(memberView(), {
      'GET /api/intake/teams/team-1/project': () => ({ body: makeProject({ summary: SUMMARY }) }),
      'GET /api/intake/teams/team-1/me': () => ({
        body: makeIntake({
          answers: { skill_level: 'never_built', roles: ['design'], device: CHROMEBOOK },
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
    expect(screen.queryByTestId('team-intake-status')).not.toBeInTheDocument()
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
          members: [makeMemberIntake()],
          counts: { complete: 0, in_progress: 0, not_started: 1, device_flags: 0 },
        },
      }),
    })
    expect(await screen.findByText('0 of 1 done')).toBeVisible()
    expect(screen.getByText('Your team leader hasn’t added a project summary yet.')).toBeVisible()
    expect(screen.queryByTestId('my-intake')).not.toBeInTheDocument()
    expect(callTo(mock, '/api/intake/teams/team-1/me').count).toBe(0)
  })

  it('on a team that isn’t approved, the leader sees that needs are for event managers only', async () => {
    // The team page's own status badge learns `rejected` in E05.S4; this section only follows
    // what the intake API says.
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
          members: [
            makeMemberIntake({ answers: makeAnswers({ needs: null, needs_hidden: true }) }),
          ],
          counts: { complete: 0, in_progress: 1, not_started: 0, device_flags: 0 },
        },
      }),
    })
    expect(
      await screen.findByText(/While your team isn’t approved, only the event managers/),
    ).toBeVisible()
    expect(screen.getByText('Only the event managers can see this now')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'See your answers' })).toBeVisible()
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
          members: [makeMemberIntake()],
          counts: { complete: 0, in_progress: 0, not_started: 1, device_flags: 0 },
        },
      }),
    })
    expect(await screen.findByTestId('team-intake-status')).toBeVisible()
    expect(screen.getByTestId('my-intake')).toBeVisible()
  })

  it('is hidden on a withdrawn team', async () => {
    renderTeamPage(makeTeam({ status: 'withdrawn', members: [] }), {})
    await screen.findByText('This team was withdrawn.')
    expect(screen.queryByRole('heading', { name: 'Intake and project' })).not.toBeInTheDocument()
  })
})
