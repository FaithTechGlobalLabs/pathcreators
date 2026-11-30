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
  DANIEL_GITHUB,
  DEVICES,
  KNOWN_GITHUB_USERS,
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
    expect(await screen.findByText('Step 1 of 6: Your experience')).toBeVisible()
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
    expect(await screen.findByText('Step 3 of 6: Your laptop')).toBeVisible()
    expect(callTo(mock, '/api/intake/teams/team-1/me', 2).body).toEqual({
      roles: ['design', 'content'],
    })
    // The list of laptops loads after the step's heading.
    await user.click(await screen.findByRole('radio', { name: /Mac with macOS 13/ }))
    expect(screen.getByTestId('docker-note')).toHaveTextContent('install Docker')
    expect((await axePage(container)).violations).toEqual([]) // with the Docker note showing
    expect(screen.getByRole('link', { name: 'Get Docker' })).toHaveAttribute(
      'href',
      'https://docs.docker.com/get-docker/',
    )
    await user.click(screen.getByRole('radio', { name: /Chromebook/ }))
    expect(screen.queryByTestId('docker-note')).toBeNull() // no Docker on a Chromebook
    const flag = screen.getByTestId('device-flag')
    expect(flag).toHaveTextContent('Creator won’t run on this device.')
    expect(flag).toHaveTextContent('ask your event manager about a loan laptop')
    expect((await axePage(container)).violations).toEqual([])
    await user.click(screen.getByRole('button', { name: 'Save and continue' }))

    // Step 4: GitHub username, with why we need it and where to get a free account.
    expect(await screen.findByText('Step 4 of 6: Your GitHub username')).toBeVisible()
    expect(callTo(mock, '/api/intake/teams/team-1/me', 3).body).toEqual({ device_os: 'chromebook' })
    expect(screen.getByRole('link', { name: /Create a free GitHub account/ })).toHaveAttribute(
      'href',
      'https://github.com/signup',
    )
    expect((await axePage(container)).violations).toEqual([])
    await user.type(screen.getByRole('textbox', { name: /Your GitHub username/ }), 'daniel-dev')
    await user.click(screen.getByRole('button', { name: 'Save and continue' }))

    // Step 5: needs, with the privacy note.
    expect(await screen.findByText('Step 5 of 6: Anything we should know')).toBeVisible()
    expect(callTo(mock, '/api/intake/teams/team-1/me', 4).body).toEqual({
      github_username: 'daniel-dev',
    })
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
    expect(callTo(mock, '/api/intake/teams/team-1/me', 5).body).toEqual({
      needs: 'Step-free access, please',
    })
    expect(screen.getByText('daniel-dev')).toBeVisible()
    expect(screen.getByTestId('device-flag')).toBeVisible()
    expect(screen.getByText('Design, Content')).toBeVisible()
    expect((await axePage(container)).violations).toEqual([])
  })

  it('reopens at the first step still missing an answer (a second session)', async () => {
    const api = intakeApi(
      makeIntake({ answers: { skill_level: 'never_built', roles: ['design'] } }),
    )
    renderAt(WIZARD, api.handlers)
    expect(await screen.findByText('Step 3 of 6: Your laptop')).toBeVisible()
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
    await screen.findByText('Step 3 of 6: Your laptop')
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
    expect(await screen.findByText('Step 4 of 6: Your GitHub username')).toBeVisible()
    expect(callTo(mock, '/api/intake/teams/team-1/me').count).toBe(1)

    await user.click(screen.getByRole('button', { name: 'Back' }))
    await user.click(await screen.findByRole('radio', { name: /Chromebook/ }))
    expect(screen.getByTestId('device-flag')).toHaveTextContent('That’s fine for a participant.')
    await user.click(screen.getByRole('radio', { name: /Mac with macOS 13/ }))
    expect(screen.queryByTestId('docker-note')).toBeNull() // participants don't run the app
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
        answers: {
          skill_level: 'experienced',
          roles: ['back_end'],
          device: MAC,
          github: DANIEL_GITHUB,
        },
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
    expect(await screen.findByText('Step 6 of 7: Your team’s project')).toBeVisible()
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

  it('on a team that is no longer taking part, shows the answers read-only and says why', async () => {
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
        'Your team is no longer taking part in Build Night Beirut, so your answers can’t change.',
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
    expect(await screen.findByText('Step 3 of 6: Your laptop')).toBeVisible()
    expect(await screen.findByText('Our list of laptops changed since you answered.')).toBeVisible()
    for (const radio of screen.getAllByRole('radio')) expect(radio).not.toBeChecked()
    // A participant may skip, which clears the old answer.
    await user.click(screen.getByRole('button', { name: 'Skip this step' }))
    await screen.findByText('Step 4 of 6: Your GitHub username')
    expect(callTo(mock, '/api/intake/teams/team-1/me', 1).body).toEqual({ device_os: null })
  })

  it('someone not on the team is told how to get in', async () => {
    renderAt(WIZARD, { 'GET /api/intake/teams/team-1/me': () => problem(404, 'not_found') })
    expect(
      await screen.findByText('You’re not on this team, so there’s no intake to fill in.'),
    ).toBeVisible()
  })
})

describe('GitHub step', () => {
  const STEP = `${WIZARD}?step=github`
  const before = { skill_level: 'experienced' as const, roles: ['back_end' as const], device: MAC }

  /** An intake API whose GitHub knows only KNOWN_GITHUB_USERS, like the fake GitHub. */
  function githubApi(start: MyIntake, outage: 'busy' | null = null) {
    const api = intakeApi(start)
    let busy = outage
    return {
      api,
      recover() {
        busy = null
      },
      handlers: {
        ...api.handlers,
        'PATCH /api/intake/teams/team-1/me': (init?: RequestInit) => {
          const body = JSON.parse(init?.body as string) as { github_username?: string | null }
          const typed = (body.github_username ?? '').trim()
          if (typed && !busy && !KNOWN_GITHUB_USERS.includes(typed.toLowerCase())) {
            return {
              status: 422,
              body: {
                detail: {
                  code: 'github_username_not_found',
                  message:
                    'That GitHub username doesn’t exist. Check the spelling. You can find yours at github.com/settings/profile.',
                  field: 'github_username',
                },
              },
            }
          }
          const saved = api.handlers['PATCH /api/intake/teams/team-1/me'](init).body
          if (busy && typed) {
            const github = {
              ...DANIEL_GITHUB,
              username: typed,
              user_id: null,
              verified: false,
              state: 'unchecked' as const,
            }
            const unchecked: MyIntake = {
              ...saved,
              answers: { ...saved.answers, github: { ...github, avatar_url: null } },
              github_notice: {
                code: 'github_busy',
                message:
                  'We saved your username, but GitHub is busy right now, so we couldn’t check it yet. You can carry on. Come back to this step later and check it again.',
              },
            }
            return { body: unchecked }
          }
          return { body: saved }
        },
      } satisfies Record<string, Handler>,
    }
  }

  it('explains why, links to a free account, and blocks a builder without a username', async () => {
    const user = userEvent.setup()
    const { handlers } = githubApi(makeIntake({ answers: before }))
    const { mock, container } = renderAt(WIZARD, handlers)
    expect(await screen.findByText('Step 4 of 6: Your GitHub username')).toBeVisible()
    expect(screen.getByRole('heading', { name: 'Why we need this' })).toBeVisible()
    expect(screen.getByText(/we use your username to invite you/)).toBeVisible()
    const link = screen.getByRole('link', { name: /Create a free GitHub account/ })
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAccessibleName(/opens in a new tab/)
    await user.click(screen.getByRole('button', { name: 'Save and continue' }))
    const field = screen.getByRole('textbox', { name: /Your GitHub username/ })
    expect(field).toHaveAttribute('aria-invalid', 'true')
    expect(field).toHaveAccessibleDescription(/create a free one first/)
    expect(callTo(mock, '/api/intake/teams/team-1/me').count).toBe(1) // only the GET
    expect((await axePage(container)).violations).toEqual([])
  })

  it('a username GitHub doesn’t know stays on the step with the reason, then a real one saves', async () => {
    const user = userEvent.setup()
    const { handlers } = githubApi(makeIntake({ answers: before }))
    const { container } = renderAt(STEP, handlers)
    const field = await screen.findByRole('textbox', { name: /Your GitHub username/ })
    await user.type(field, 'daniel-does-not-exist')
    await user.click(screen.getByRole('button', { name: 'Save and continue' }))
    expect(await screen.findByText(/That GitHub username doesn’t exist/)).toBeVisible()
    expect(field).toHaveAttribute('aria-invalid', 'true')
    expect(field).toHaveValue('daniel-does-not-exist') // kept, so it can be fixed
    expect(screen.getByText('Step 4 of 6: Your GitHub username')).toBeVisible()
    expect(screen.queryByText('We couldn’t save this step.')).not.toBeInTheDocument()
    expect((await axePage(container)).violations).toEqual([])

    await user.clear(field)
    await user.type(field, 'daniel-dev')
    await user.click(screen.getByRole('button', { name: 'Save and continue' }))
    expect(await screen.findByText('Step 5 of 6: Anything we should know')).toBeVisible()
  })

  it('shows the account GitHub found, with its picture, when coming back to the step', async () => {
    const { container } = renderAt(
      STEP,
      githubApi(makeIntake({ answers: { ...before, github: DANIEL_GITHUB } })).handlers,
    )
    const found = await screen.findByText(/GitHub found/)
    expect(found).toHaveTextContent('GitHub found Daniel-Dev.')
    const avatar = container.querySelector('img')
    expect(avatar).toHaveAttribute('src', DANIEL_GITHUB.avatar_url)
    expect(avatar).toHaveAttribute('alt', '')
    expect((await axePage(container)).violations).toEqual([])
  })

  it('when GitHub is busy, says so honestly and lets the builder carry on', async () => {
    const user = userEvent.setup()
    const gh = githubApi(makeIntake({ answers: before }), 'busy')
    const { mock, container } = renderAt(STEP, gh.handlers)
    await user.type(
      await screen.findByRole('textbox', { name: /Your GitHub username/ }),
      'daniel-dev',
    )
    await user.click(screen.getByRole('button', { name: 'Save and continue' }))
    expect(
      await screen.findByText('We couldn’t check your username with GitHub yet.'),
    ).toBeVisible()
    expect(screen.getByText(/GitHub is busy right now/)).toBeVisible()
    expect((await axePage(container)).violations).toEqual([])
    // Not blocked: continuing moves on without saving again.
    await user.click(screen.getByRole('button', { name: 'Save and continue' }))
    expect(await screen.findByText('Step 5 of 6: Anything we should know')).toBeVisible()
    expect(callTo(mock, '/api/intake/teams/team-1/me').count).toBe(2) // GET + one PATCH

    // Later, back on the step, "Check again" asks GitHub once more.
    gh.recover()
    await user.click(screen.getByRole('button', { name: 'Back' }))
    expect(
      await screen.findByText('We haven’t been able to check daniel-dev with GitHub yet.'),
    ).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Check again' }))
    expect(await screen.findByText(/GitHub found/)).toBeVisible()
    expect(callTo(mock, '/api/intake/teams/team-1/me', 2).body).toEqual({
      github_username: 'daniel-dev',
    })
  })

  it('asks the member to confirm an account found in the background, then verifies it', async () => {
    const user = userEvent.setup()
    const candidate = {
      ...DANIEL_GITHUB,
      verified: false,
      state: 'pending_confirmation' as const,
    }
    const { handlers } = githubApi(makeIntake({ answers: { ...before, github: candidate } }))
    const { mock, container } = renderAt(STEP, handlers)
    expect(
      await screen.findByRole('heading', { name: 'Is this your GitHub account?' }),
    ).toBeVisible()
    expect(container.querySelector('img')).toHaveAttribute('src', DANIEL_GITHUB.avatar_url)
    expect((await axePage(container)).violations).toEqual([])
    await user.click(screen.getByRole('button', { name: 'Yes, that’s me' }))
    expect(await screen.findByText(/GitHub found/)).toBeVisible()
    expect(callTo(mock, '/api/intake/teams/team-1/me', 1).body).toEqual({
      github_username: 'Daniel-Dev',
      github_confirm_user_id: DANIEL_GITHUB.user_id,
    })
  })

  it('the review flags a username that isn’t verified, without blocking', async () => {
    const unchecked = { ...DANIEL_GITHUB, verified: false, state: 'unchecked' as const }
    renderAt(`${WIZARD}?step=review`, {
      'GET /api/intake/teams/team-1/me': () => ({
        body: makeIntake({ answers: { ...before, github: unchecked } }),
      }),
    })
    expect(await screen.findByText('Your intake is complete. Thank you.')).toBeVisible()
    expect(screen.getByText('Worth another look: your GitHub username.')).toBeVisible()
    expect(screen.getByText('Daniel-Dev (not checked with GitHub yet)')).toBeVisible()
  })

  it('participants may skip it', async () => {
    const user = userEvent.setup()
    const { handlers } = githubApi(makeIntake({ is_builder: false, answers: before }))
    const { mock } = renderAt(STEP, handlers)
    expect(
      await screen.findByText(/You’re joining as a participant, so this is optional/),
    ).toBeVisible()
    expect(screen.getByRole('textbox', { name: /Your GitHub username/ })).not.toBeRequired()
    await user.click(screen.getByRole('button', { name: 'Skip this step' }))
    expect(await screen.findByText(/Anything we should know/, { selector: 'p' })).toBeVisible()
    expect(callTo(mock, '/api/intake/teams/team-1/me').count).toBe(1)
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
          team_open: true,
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

  it('on a team that is no longer taking part, the leader sees that needs are for event managers only', async () => {
    // A rejected team behaves like a pending one; only a closed team (withdrawn) hides needs.
    // This section only follows what the intake API says.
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
    expect(screen.getByText('Only the event managers can see this now')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'See your answers' })).toBeVisible()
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
    expect(await screen.findByTestId('team-intake-status')).toBeVisible()
    expect(screen.getByTestId('my-intake')).toBeVisible()
  })

  it('is hidden on a withdrawn team', async () => {
    renderTeamPage(makeTeam({ status: 'withdrawn', members: [] }), {})
    await screen.findByText('This team was withdrawn.')
    expect(screen.queryByRole('heading', { name: 'Intake and project' })).not.toBeInTheDocument()
  })
})
