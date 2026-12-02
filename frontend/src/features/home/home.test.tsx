import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { signedIn, signedOut, stubApi } from '../../app/auth/testing'
import { axe } from '../../test/axe'
import { attentionTotal, currentEvents, fetchHome } from './api'
import { greeting } from './format'
import { HomePage } from './HomePage'
import { inviteDestination } from './invite-link'
import { leaderHome, managedEvent, managerHome, pendingTeam } from './testing'

afterEach(() => {
  vi.unstubAllGlobals()
})

function renderHome(state?: unknown) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const router = createMemoryRouter(
    [
      { path: '/', element: <HomePage /> },
      { path: '*', element: <h1>Another page</h1> },
    ],
    { initialEntries: [{ pathname: '/', state }] },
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
    expect(strip.getByText(/^AI open until/)).toBeInTheDocument()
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
    stubApi(signedIn(), leaderHome(pendingTeam()))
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
    // A pending team can ask for help too (#24).
    const shortcuts = within(screen.getByRole('navigation', { name: 'Team shortcuts' }))
    expect(shortcuts.getByRole('link', { name: 'Get help' })).toHaveAttribute(
      'href',
      '/teams/team-1#section-get-help',
    )
  })

  it('someone on no team is pointed at their invite or at registering a team', async () => {
    stubApi(signedIn(), leaderHome(null))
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

  it('after a participant invite, welcomes you with the two ways onto a team (#19)', async () => {
    stubApi(signedIn(), leaderHome(null))
    renderHome({ welcome: { event: 'Build Night Beirut' } })
    expect(
      await screen.findByRole('heading', {
        name: 'Welcome. Next: register a team, or open a team link from your leader',
      }),
    ).toBeInTheDocument()
    expect(screen.getByText(/You’re in for Build Night Beirut/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Register a team' })).toHaveAttribute(
      'href',
      '/teams#register',
    )
    expect(screen.getByRole('textbox', { name: 'Invite link' })).toBeInTheDocument()
  })

  it('says so when nothing loads, and tries again', async () => {
    stubApi(signedIn(), { 'GET /api/me/home': () => ({ status: 503, body: {} }) })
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
    // The ended event stays under All events (/events), not on the home page.
    expect(names).toEqual(['Beirut Build Night'])
    expect(screen.queryByText('Nairobi Build Night')).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'All events' })).toHaveAttribute('href', '/events')
    expect(list.getByText('2 teams to approve')).toBeInTheDocument()
    expect(list.getByText('3 open help requests')).toBeInTheDocument()
    expect(list.getByText('1 alert')).toBeInTheDocument()
    expect(list.getByText('Live')).toBeInTheDocument()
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

  it('shows only live and upcoming events: live first, then the soonest upcoming', () => {
    const later = managedEvent('ev-later', 'Later', 'upcoming')
    later.starts_at = new Date(Date.parse(later.starts_at) + 86_400_000).toISOString()
    const events = [
      managedEvent('ev-old', 'Staging smoke 1', 'past'),
      later,
      managedEvent('ev-soon', 'Soon', 'upcoming'),
      managedEvent('ev-live', 'Live now', 'live'),
      managedEvent('ev-old2', 'Staging smoke 2', 'past'),
    ].map((event) => ({ ...event, alerts: null }))
    expect(currentEvents(events).map((e) => e.name)).toEqual(['Live now', 'Soon', 'Later'])
  })

  it('with only ended events, offers to create one and keeps All events', async () => {
    const body = {
      role: 'manager',
      team: null,
      other_teams: 0,
      managed_events: [
        managedEvent('ev-a', 'Staging smoke 20261201-1010', 'past'),
        managedEvent('ev-b', 'Staging smoke 20261202-0915', 'past'),
      ],
    }
    stubApi(signedIn({ roles: ['event-manager', 'participant'] }), {
      'GET /api/me/home': () => ({ body }),
    })
    const { container } = renderHome()
    expect(
      await screen.findByRole('heading', { name: 'No live or upcoming events' }),
    ).toBeInTheDocument()
    expect(screen.queryByTestId('managed-events')).not.toBeInTheDocument()
    expect(screen.queryByText(/Staging smoke/)).not.toBeInTheDocument()
    const create = screen.getAllByRole('link', { name: 'Create event' })
    expect(create.length).toBeGreaterThanOrEqual(2) // the header's, and the empty state's
    for (const link of create) expect(link).toHaveAttribute('href', '/events/new')
    expect(screen.getByRole('link', { name: 'All events' })).toHaveAttribute('href', '/events')
    expect(await axe(container)).toHaveNoViolations()
  })
})

describe('home data (GET /api/me/home)', () => {
  it('reads alerts only for current events, and counts what needs a manager', async () => {
    const api = stubApi(signedIn(), managerHome())
    const manager = await fetchHome()
    expect(manager.role).toBe('manager')
    expect(manager.managed_events?.map((e) => e.alerts)).toEqual([1, null])
    expect(attentionTotal(manager)).toBe(5)
    const urls = api.mock.calls.map(([url]) => (typeof url === 'string' ? url : ''))
    expect(urls.filter((u) => u.includes('/api/alerts/'))).toEqual(['/api/alerts/events/ev-live'])
  })

  it('leaves alerts out when they fail to load, not the page', async () => {
    stubApi(signedIn(), {
      ...managerHome(),
      'GET /api/alerts/events/ev-live': () => ({ status: 500, body: {} }),
    })
    const manager = await fetchHome()
    expect(manager.managed_events?.[0]?.alerts).toBeNull()
    expect(attentionTotal(manager)).toBe(5)
  })

  it('a team member gets no events section', async () => {
    stubApi(signedIn(), leaderHome())
    const home = await fetchHome()
    expect(home.role).toBe('leader')
    expect(home.managed_events).toBeNull()
    expect(attentionTotal(home)).toBe(0)
  })

  it('greets by the time of day', () => {
    expect(greeting(new Date(2030, 0, 1, 9))).toBe('Good morning')
    expect(greeting(new Date(2030, 0, 1, 14))).toBe('Good afternoon')
    expect(greeting(new Date(2030, 0, 1, 20))).toBe('Good evening')
    expect(greeting(new Date(2030, 0, 1, 2))).toBe('Good evening')
  })
})
