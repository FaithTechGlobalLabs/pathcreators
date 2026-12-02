import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { makeUser, signedIn, signedOut, stubApi } from '../../app/auth/testing'
import { axe } from '../../test/axe'
import { attentionTotal, byCurrent, composeHome, nextActionFor, phaseOf } from './api'
import { greeting } from './format'
import { HomePage } from './HomePage'
import { inviteDestination } from './invite-link'
import { leaderHome, managerHome, readiness, teamSummary } from './testing'

afterEach(() => {
  vi.unstubAllGlobals()
})

function renderHome() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const router = createMemoryRouter(
    [
      { path: '/', element: <HomePage /> },
      { path: '*', element: <h1>Another page</h1> },
    ],
    { initialEntries: ['/'] },
  )
  const view = render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
  return { ...view, router }
}

describe('home, signed out: the landing page', () => {
  it('says what PathCreators is, how it works and who it is for, with a way in', async () => {
    stubApi(signedOut)
    const { container } = renderHome()
    expect(
      await screen.findByRole('heading', { level: 1, name: /Your build night toolbox/ }),
    ).toBeInTheDocument()
    for (const name of ['How a build night goes', 'What your team gets', 'Who it is for']) {
      expect(screen.getByRole('heading', { level: 2, name })).toBeInTheDocument()
    }
    // The steps are a real sequence, in order.
    const howItWorks = screen.getByRole('region', { name: 'How a build night goes' })
    expect(within(howItWorks).getAllByRole('heading', { level: 3 })[0]).toHaveTextContent(
      'Open your invite',
    )
    expect(screen.getAllByRole('link', { name: 'Sign in' })[0]).toHaveAttribute('href', '/sign-in')
    expect(screen.getByRole('link', { name: 'Got an invite link? Open it' })).toHaveAttribute(
      'href',
      '#invite-link',
    )
    expect(screen.getByRole('link', { name: 'See how it was built' })).toHaveAttribute(
      'href',
      '/how-this-was-built',
    )
    expect(await axe(container)).toHaveNoViolations()
  })

  it('opens a pasted invite link, and refuses anything else', async () => {
    stubApi(signedOut)
    const { router } = renderHome()
    const user = userEvent.setup()
    const field = await screen.findByRole('textbox', { name: 'Invite link' })
    await user.type(field, 'https://evil.example.com/invite#token=abc')
    await user.click(screen.getByRole('button', { name: 'Open invite link' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/isn’t a PathCreators invite link/)
    expect(field).toHaveAttribute('aria-invalid', 'true')

    await user.clear(field)
    await user.type(field, `${window.location.origin}/join#token=abcdefghijklmnop`)
    await user.click(screen.getByRole('button', { name: 'Open invite link' }))
    await waitFor(() => {
      expect(router.state.location.pathname).toBe('/join')
    })
    expect(router.state.location.hash).toBe('#token=abcdefghijklmnop')
  })
})

describe('inviteDestination', () => {
  const origin = 'https://pathcreators.example.org'
  it('keeps our invite, join and sign-in links with their token', () => {
    expect(inviteDestination(`${origin}/invite#token=t`, origin)).toBe('/invite#token=t')
    expect(inviteDestination(` ${origin}/join/#token=t `, origin)).toBe('/join#token=t')
    expect(inviteDestination('/sign-in/link#token=t', origin)).toBe('/sign-in/link#token=t')
  })
  it('refuses other sites, other pages and text that is not a link', () => {
    expect(inviteDestination('https://evil.example.com/invite#token=t', origin)).toBeNull()
    expect(inviteDestination(`${origin}/account`, origin)).toBeNull()
    expect(inviteDestination('javascript:alert(1)', origin)).toBeNull()
    expect(inviteDestination('', origin)).toBeNull()
  })
})

describe('home, signed in: builders and leaders', () => {
  it('leads with the next step, then the team and its status strip', async () => {
    stubApi(signedIn(), leaderHome())
    const { container } = renderHome()
    expect(await screen.findByRole('heading', { level: 1, name: /, Maya$/ })).toBeInTheDocument()
    const next = await screen.findByTestId('next-step')
    expect(within(next).getByText('Connect Creator')).toBeInTheDocument()
    expect(
      within(next).getByRole('link', { name: 'Connect Creator on your laptop' }),
    ).toHaveAttribute('href', '/teams/team-1#section-install-claude')

    const strip = within(screen.getByTestId('status-strip'))
    expect(strip.getByText('Live')).toBeInTheDocument()
    expect(strip.getByRole('link', { name: /lamplight\.beirut/ })).toHaveAttribute(
      'href',
      'https://lamplight.beirut.apps.example.org',
    )
    expect(strip.getByText('Ready')).toBeInTheDocument()
    expect(strip.getByRole('meter')).toHaveAttribute('aria-valuenow', '85')
    expect(strip.getByText('Open')).toBeInTheDocument()
    expect(strip.getAllByText(/left/).length).toBeGreaterThan(0)

    const shortcuts = within(screen.getByRole('navigation', { name: 'Team shortcuts' }))
    expect(shortcuts.getByRole('link', { name: 'Team page' })).toHaveAttribute(
      'href',
      '/teams/team-1',
    )
    expect(shortcuts.getByRole('link', { name: 'Get help' })).toBeInTheDocument()
    expect(await axe(container)).toHaveNoViolations()
  })

  it('a pending team waits for approval, and starts the intake first', async () => {
    const pending = teamSummary({ status: 'pending', phase: 'upcoming' })
    stubApi(
      signedIn(),
      leaderHome(
        pending,
        readiness({
          environment: 'not_approved',
          items: [{ key: 'intake', status: 'todo', reason: 'not_started' }],
        }),
      ),
    )
    renderHome()
    const next = await screen.findByTestId('next-step')
    expect(within(next).getByRole('link', { name: 'Start your intake' })).toHaveAttribute(
      'href',
      '/teams/team-1/intake',
    )
    expect(screen.getByText('Waiting for approval')).toBeInTheDocument()
    expect(within(screen.getByTestId('status-strip')).getAllByText('After approval')).toHaveLength(
      3,
    )
  })

  it('someone on no team is pointed at their invite or at registering a team', async () => {
    stubApi(signedIn(), { 'GET /api/teams/mine': () => ({ body: [] }) })
    renderHome()
    expect(
      await screen.findByRole('heading', { name: 'You’re not on a team yet' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Register a team' })).toHaveAttribute(
      'href',
      '/teams#register',
    )
    expect(screen.getByRole('textbox', { name: 'Invite link' })).toBeInTheDocument()
  })

  it('says so when nothing loads, and tries again', async () => {
    stubApi(signedIn(), { 'GET /api/teams/mine': () => ({ status: 503, body: {} }) })
    renderHome()
    expect(
      await screen.findByRole('heading', { name: "We couldn't load your home page" }),
    ).toBeInTheDocument()
    stubApi(signedIn(), leaderHome())
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByTestId('next-step')).toBeInTheDocument()
  })
})

describe('home, signed in: managers and admins', () => {
  it('lists the events they run, live first, with what needs them', async () => {
    stubApi(signedIn({ roles: ['event-manager', 'participant'] }), managerHome())
    const { container } = renderHome()
    const list = within(await screen.findByTestId('managed-events'))
    const names = list.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)
    expect(names).toEqual(['Beirut Build Night', 'Nairobi Build Night'])
    expect(list.getByText('2 teams to approve')).toBeInTheDocument()
    expect(list.getByText('3 open help requests')).toBeInTheDocument()
    expect(list.getByText('1 alert')).toBeInTheDocument()
    expect(list.getByText('Live now')).toBeInTheDocument()
    expect(
      list.getByRole('link', { name: /^Open console\s*for Beirut Build Night$/ }),
    ).toHaveAttribute('href', '/console')
    expect(screen.getByText('5 things need you across your events.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Create event' })).toHaveAttribute(
      'href',
      '/events/new',
    )
    expect(screen.getByRole('link', { name: 'Invite people' })).toBeInTheDocument()
    expect(await axe(container)).toHaveNoViolations()
  })
})

describe('home data (interim composition until GET /api/me/home)', () => {
  it('works out the phase and sorts live, then upcoming, then past', () => {
    const now = Date.parse('2030-01-10T12:00:00Z')
    expect(phaseOf('2030-01-10T10:00:00Z', '2030-01-10T14:00:00Z', now)).toBe('live')
    expect(phaseOf('2030-01-11T10:00:00Z', '2030-01-11T14:00:00Z', now)).toBe('upcoming')
    expect(phaseOf('2030-01-09T10:00:00Z', '2030-01-09T14:00:00Z', now)).toBe('past')
    const items = [
      { id: 'past', starts_at: '2030-01-01T00:00:00Z', ends_at: '2030-01-01T05:00:00Z' },
      { id: 'later', starts_at: '2030-02-01T00:00:00Z', ends_at: '2030-02-01T05:00:00Z' },
      { id: 'soon', starts_at: '2030-01-12T00:00:00Z', ends_at: '2030-01-12T05:00:00Z' },
      { id: 'live', starts_at: '2030-01-10T10:00:00Z', ends_at: '2030-01-10T14:00:00Z' },
    ]
    expect(byCurrent(items, (i) => i, now).map((i) => i.id)).toEqual([
      'live',
      'soon',
      'later',
      'past',
    ])
  })

  it('picks the next action the way the API does', () => {
    const team = { id: 't', status: 'approved' as const, my_role: 'leader' as const }
    expect(nextActionFor(team, 'past', null).kind).toBe('view_team')
    expect(nextActionFor({ ...team, status: 'rejected' }, 'upcoming', null).kind).toBe(
      'see_decision',
    )
    expect(
      nextActionFor({ ...team, status: 'rejected', my_role: 'member' }, 'upcoming', null).kind,
    ).toBe('view_team')
    const intake = readiness({ items: [{ key: 'intake', status: 'todo', reason: 'in_progress' }] })
    expect(nextActionFor(team, 'upcoming', intake).kind).toBe('continue_intake')
    expect(nextActionFor({ ...team, status: 'pending' }, 'upcoming', readiness()).kind).toBe(
      'await_approval',
    )
    expect(nextActionFor(team, 'live', readiness()).kind).toBe('connect_creator')
    expect(nextActionFor(team, 'live', readiness({ role: 'participant' })).kind).toBe('open_team')
    expect(nextActionFor(team, 'upcoming', readiness()).kind).toBe('get_ready')
  })

  it('names the role and counts what needs a manager', async () => {
    stubApi(signedIn(), leaderHome())
    expect((await composeHome(makeUser())).role).toBe('leader')
    stubApi(signedIn(), managerHome())
    const manager = await composeHome(makeUser({ roles: ['event-manager', 'participant'] }))
    expect(manager.role).toBe('manager')
    expect(attentionTotal(manager)).toBe(5)
    const admin = await composeHome(makeUser({ roles: ['admin', 'participant'] }))
    expect(admin.role).toBe('admin')
  })

  it('greets by the time of day', () => {
    expect(greeting(new Date(2030, 0, 1, 9))).toBe('Good morning')
    expect(greeting(new Date(2030, 0, 1, 14))).toBe('Good afternoon')
    expect(greeting(new Date(2030, 0, 1, 20))).toBe('Good evening')
    expect(greeting(new Date(2030, 0, 1, 2))).toBe('Good evening')
  })
})
