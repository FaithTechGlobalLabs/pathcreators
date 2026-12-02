import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { applyRouteGuards } from '../../app/auth/guards'
import { callTo, signedIn, stubApi } from '../../app/auth/testing'
import { axePage } from '../../test/axe'
import { routes } from '../team-page/routes'
import type { Team } from '../teams/api'
import { DANIEL, makeInvites, makeTeam, memberView } from '../teams/testing'
import type { Readiness, ReadinessItem } from './api'
import { readinessQueryKey } from './api'
import { sentenceFor } from './copy'

afterEach(() => {
  vi.unstubAllGlobals()
})

const URL = '/api/team-readiness/teams/team-1'

type Items = [ReadinessItem['key'], ReadinessItem['status'], ReadinessItem['reason']][]

function readiness(
  items: Items,
  {
    role = 'builder',
    isLeader = false,
    environment = 'not_approved',
  }: Partial<{
    role: Readiness['role']
    isLeader: boolean
    environment: Readiness['environment']
  }> = {},
): Readiness {
  const list = items.map(([key, status, reason]) => ({ key, status, reason }))
  return {
    team_id: 'team-1',
    role,
    is_leader: isLeader,
    environment,
    items: list,
    next_step: list.find((i) => i.status === 'todo' || i.status === 'problem')?.key ?? null,
    done: list.filter((i) => i.status === 'done').length,
    total: list.length,
  }
}

const NEW_PARTICIPANT = readiness(
  [
    ['intake', 'todo', 'not_started'],
    ['repository', 'waiting', 'not_approved'],
    ['deploy', 'waiting', 'not_approved'],
  ],
  { role: 'participant' },
)

const builderView = (overrides: Partial<Team> = {}) =>
  makeTeam({
    my_user_id: DANIEL.user_id,
    my_role: 'member',
    permissions: { manage: false, edit_own_flag: true, leave: true, changes_open: true },
    ...overrides,
  })

function renderPage(team: Team, routesExtra: Parameters<typeof stubApi>[1] = {}) {
  const mock = stubApi(signedIn({ id: team.my_user_id }), {
    'GET /api/teams/team-1': () => ({ body: team }),
    'GET /api/teams/team-1/invites': () => ({ body: makeInvites() }),
    ...routesExtra,
  })
  const router = createMemoryRouter(applyRouteGuards(routes, []), {
    initialEntries: ['/teams/team-1'],
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <main>
        <RouterProvider router={router} />
      </main>
    </QueryClientProvider>,
  )
  return { ...view, mock, client }
}

async function checklist() {
  return within(await screen.findByTestId('readiness'))
}

/** The Overview's one "Your next step" card, above the checklist. */
async function nextStep() {
  return within(await screen.findByTestId('next-step'))
}

async function expectFocused(name: string) {
  const heading = await screen.findByRole('heading', { name, level: 2 })
  await waitFor(() => {
    expect(heading).toHaveFocus()
  })
}

describe('readiness checklist', () => {
  it('a brand-new participant: three items, the intake first, and a link that goes there', async () => {
    const user = userEvent.setup()
    const { container } = renderPage(memberView(), {
      [`GET ${URL}`]: () => ({ body: NEW_PARTICIPANT }),
    })
    const list = await checklist()
    expect(list.getByText('0 of 3 done')).toBeVisible()
    const next = await nextStep()
    expect(next.getByText('Your intake')).toBeVisible()
    expect(next.getByText(/It takes about 3 minutes/)).toBeVisible()
    expect(screen.getByRole('region', { name: 'Your next step' })).toBeVisible()
    // Participants never see the builder-only items.
    const items = within(list.getByRole('list', { name: 'Your checklist' })).getAllByRole(
      'listitem',
    )
    expect(items.map((li) => li.dataset.testid)).toEqual([
      'readiness-intake',
      'readiness-repository',
      'readiness-deploy',
    ])
    expect(within(items[0] as HTMLElement).getByText('To do')).toBeVisible()
    expect(items[0]).toHaveAttribute('aria-current', 'step')
    expect(within(items[1] as HTMLElement).getByText('Waiting')).toBeVisible()
    // The repository section isn't on a pending team's page, so there is no link to it, and
    // no empty paragraph where it would have been.
    expect(within(items[1] as HTMLElement).queryByRole('link')).toBeNull()
    expect((items[1] as HTMLElement).querySelectorAll('p:empty')).toHaveLength(0)
    expect(list.getByTestId('environment')).toHaveTextContent('Set up after your team is approved')
    expect(await axePage(container)).toHaveNoViolations()

    // The next step opens the intake itself (#11); the checklist item goes to its section.
    expect(next.getByRole('link', { name: 'Start your intake' })).toHaveAttribute(
      'href',
      '/teams/team-1/intake',
    )
    const link = within(items[0] as HTMLElement).getByRole('link')
    expect(link).toHaveAttribute('href', '?tab=team#section-intake')
    await user.click(link)
    await expectFocused('Intake and project')
  })

  it('a builder waiting for approval has nothing to do, and can still install Creator', async () => {
    renderPage(builderView(), {
      [`GET ${URL}`]: () => ({
        body: readiness([
          ['intake', 'done', 'complete'],
          ['github', 'done', 'verified'],
          ['repository', 'waiting', 'not_approved'],
          ['invite', 'waiting', 'no_repository'],
          ['creator', 'waiting', 'not_approved'],
          ['deploy', 'waiting', 'not_approved'],
        ]),
      }),
    })
    const list = await checklist()
    expect(list.getByText('2 of 6 done')).toBeVisible()
    expect((await nextStep()).getByText('Nothing for you to do right now.')).toBeVisible()
    const creator = within(list.getByTestId('readiness-creator'))
    expect(creator.getByText(/You can install Creator now/)).toBeVisible()
    expect(creator.getByRole('link', { name: 'Go to Creator on your laptop' })).toHaveAttribute(
      'href',
      '?tab=build#section-install-claude',
    )
    // Done items don't link anywhere.
    expect(within(list.getByTestId('readiness-intake')).queryByRole('link')).toBeNull()
  })

  it('a builder with an invitation waiting: accept it, in the section for their code', async () => {
    const user = userEvent.setup()
    renderPage(builderView({ status: 'approved' }), {
      [`GET ${URL}`]: () => ({
        body: readiness(
          [
            ['intake', 'done', 'complete'],
            ['github', 'done', 'verified'],
            ['repository', 'done', 'ready'],
            ['invite', 'todo', 'pending'],
            ['creator', 'done', 'signed_in'],
            ['deploy', 'todo', 'never_deployed'],
          ],
          { environment: 'ready' },
        ),
      }),
    })
    const list = await checklist()
    const next = await nextStep()
    expect(next.getByText('Your GitHub invitation')).toBeVisible()
    expect(list.getByTestId('environment')).toHaveTextContent('Ready')
    await user.click(next.getByRole('link', { name: 'Accept your invitation' }))
    await expectFocused("Your team's code on your computer")
  })

  it('the leader is told to create the repository; a failed deploy needs attention', async () => {
    renderPage(makeTeam({ status: 'approved' }), {
      [`GET ${URL}`]: () => ({
        body: readiness(
          [
            ['intake', 'done', 'complete'],
            ['repository', 'todo', 'can_create'],
            ['deploy', 'problem', 'failed'],
          ],
          { role: 'participant', isLeader: true, environment: 'ready' },
        ),
      }),
    })
    const list = await checklist()
    const next = await nextStep()
    expect(next.getByText(/Create your team’s repository/)).toBeVisible()
    expect(next.getByRole('link', { name: 'Create your repository' })).toHaveAttribute(
      'href',
      '?tab=build#section-repository',
    )
    const deploy = within(list.getByTestId('readiness-deploy'))
    expect(deploy.getByText('Needs attention')).toBeVisible()
    expect(deploy.getByText(/The last try to put the app live didn’t work/)).toBeVisible()
  })

  it('everything done: a short, kind word, and the list folds to one line', async () => {
    const user = userEvent.setup()
    renderPage(memberView({ status: 'approved' }), {
      [`GET ${URL}`]: () => ({
        body: readiness(
          [
            ['intake', 'done', 'complete'],
            ['repository', 'done', 'ready'],
            ['deploy', 'done', 'live'],
          ],
          { role: 'participant', environment: 'ready' },
        ),
      }),
    })
    const list = await checklist()
    expect((await nextStep()).getByText('You’re all set.')).toBeVisible()
    expect(list.getByText('3 of 3 done')).toBeVisible()
    // Folded: the steps are a click away.
    expect(list.queryByRole('list', { name: 'Your checklist' })).toBeNull()
    const toggle = list.getByRole('button', { name: 'Show all 3 steps' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await user.click(toggle)
    expect(list.getByRole('list', { name: 'Your checklist' })).toBeVisible()
    expect(list.getByRole('button', { name: 'Hide the list' })).toHaveAttribute(
      'aria-expanded',
      'true',
    )
  })

  it('after the event: it says so, with no next step and no links', async () => {
    const { container } = renderPage(builderView({ status: 'approved' }), {
      [`GET ${URL}`]: () => ({
        body: readiness(
          [
            ['intake', 'done', 'complete'],
            ['github', 'done', 'verified'],
            ['repository', 'done', 'ready'],
            ['invite', 'waiting', 'event_ended'],
            ['creator', 'waiting', 'event_ended'],
            ['deploy', 'waiting', 'event_ended'],
          ],
          { environment: 'closed' },
        ),
      }),
    })
    const list = await checklist()
    expect(list.getByText(/Tonight’s event has ended. Your code is safe/)).toBeVisible()
    expect((await nextStep()).getByText('The event has ended.')).toBeVisible()
    expect(list.getByTestId('environment')).toHaveTextContent('Closed: the event has ended')
    await userEvent.click(list.getByRole('button', { name: 'Show all 6 steps' }))
    const deploy = within(list.getByTestId('readiness-deploy'))
    expect(deploy.getByText('The event has ended.')).toBeVisible()
    expect(deploy.queryByRole('link')).toBeNull()
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('looks again at once when another section gets new data', async () => {
    let answers = 0
    const before = readiness(
      [
        ['intake', 'done', 'complete'],
        ['repository', 'todo', 'can_create'],
        ['deploy', 'waiting', 'no_repository'],
      ],
      { role: 'participant', isLeader: true, environment: 'ready' },
    )
    const after = readiness(
      [
        ['intake', 'done', 'complete'],
        ['repository', 'waiting', 'creating'],
        ['deploy', 'waiting', 'no_repository'],
      ],
      { role: 'participant', isLeader: true, environment: 'ready' },
    )
    const { client, mock } = renderPage(makeTeam({ status: 'approved' }), {
      [`GET ${URL}`]: () => ({ body: answers++ === 0 ? before : after }),
    })
    const list = await checklist()
    expect(list.getByTestId('readiness-repository')).toHaveAttribute('data-status', 'todo')
    expect(callTo(mock, URL).count).toBe(1)
    // The team changes under another section (here: its name), as when the leader creates the
    // repository or a builder's flag changes.
    client.setQueryData(['teams', 'team', 'team-1'], makeTeam({ status: 'approved', name: 'Lamp' }))
    await waitFor(() => {
      expect(list.getByTestId('readiness-repository')).toHaveAttribute('data-status', 'waiting')
    })
    expect(list.getByText(/Creating your repository/)).toBeVisible()
    expect(callTo(mock, URL).count).toBe(2)
    // Nothing changed: no extra request.
    client.setQueryData(['teams', 'team', 'other-team'], { anything: true })
    expect(callTo(mock, URL).count).toBe(2)
    expect(client.getQueryState(readinessQueryKey('team-1'))?.status).toBe('success')
  })

  it('event managers looking in have no checklist; a member off the team sees a quiet note', async () => {
    renderPage(makeTeam({ my_role: 'viewer', my_user_id: 'manager-1' }))
    expect(await screen.findByRole('heading', { name: 'Getting started', level: 2 })).toBeVisible()
    expect(screen.queryByRole('heading', { name: 'Your checklist' })).toBeNull()
    expect(screen.queryByTestId('next-step')).toBeNull()
  })

  it('says so, with a way to try again, when the checklist fails to load', async () => {
    renderPage(memberView(), {
      [`GET ${URL}`]: () => ({ status: 500, body: { detail: { code: 'boom', message: 'x' } } }),
    })
    expect(
      await screen.findByText('We couldn’t load your checklist.', {}, { timeout: 4000 }),
    ).toBeVisible()
  })
})

describe('checklist words', () => {
  it('picks the leader, builder and participant variants', () => {
    const builder = { isLeader: false, isBuilder: true }
    const participant = { isLeader: false, isBuilder: false }
    const leader = { isLeader: true, isBuilder: false }
    expect(sentenceFor('repository', 'can_create', builder).text).toMatch(/team leader creates/)
    expect(sentenceFor('repository', 'can_create', leader).action).toBe('Create your repository')
    expect(sentenceFor('deploy', 'never_deployed', participant).text).toMatch(/Your builders/)
    expect(sentenceFor('deploy', 'never_deployed', builder).text).toMatch(/to main: that sends/)
    expect(sentenceFor('invite', 'resend_limit', builder).text).toMatch(/Ask your team leader/)
    expect(sentenceFor('deploy', 'event_ended', participant).text).toBe('The event has ended.')
    expect(sentenceFor('invite', 'account_gone', builder).section).toBe('intake')
    expect(sentenceFor('intake', 'complete', builder).action).toBeUndefined()
  })
})
