import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { applyRouteGuards } from '../../app/auth/guards'
import { callTo, signedIn, signedOut, stubApi, type Reply } from '../../app/auth/testing'
import { clearUntilSignOut, type SessionState } from '../../app/auth/session'
import { axePage } from '../../test/axe'
import { routes as teamPageRoutes } from '../team-page/routes'
import { nav } from './nav'
import {
  MAX_KEEP_MS,
  PENDING_INVITE_KEY,
  readPendingInvite,
  savePendingInvite,
} from './pendingInvite'
import { routes } from './routes'
import { EVENT, makePreview, makeSummary, makeTeam } from './testing'

const TOKEN = 'tok_ABCDEFGHIJKLMNOPQRSTUVWX'

beforeEach(() => {
  localStorage.clear()
})
afterEach(() => {
  vi.unstubAllGlobals()
})

function renderAt(
  path: string,
  session: SessionState,
  api: Record<string, (init?: RequestInit) => Reply> = {},
) {
  const mock = stubApi(session, api)
  const router = createMemoryRouter(
    [
      ...applyRouteGuards([...routes, ...teamPageRoutes], [nav]),
      { path: 'sign-in', element: <h1>Sign in page</h1> },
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

describe('nav', () => {
  it('shows "Your teams" to signed-in people only', () => {
    expect(nav).toMatchObject({ to: '/teams', label: 'Your teams', roles: ['participant'] })
  })
})

describe('join page', () => {
  it('with no invite, takes a pasted link and opens it on the same page (#10)', async () => {
    const user = userEvent.setup()
    const { container } = renderAt('/join', signedIn(), {
      'POST /api/teams/invites/preview': () => ({ body: makePreview() }),
    })
    expect(
      await screen.findByRole('heading', { name: 'Open the link from your invite' }),
    ).toBeVisible()
    expect((await axePage(container)).violations).toEqual([])
    await user.type(
      screen.getByRole('textbox', { name: 'Invite link' }),
      `${window.location.origin}/join#token=${TOKEN}`,
    )
    await user.click(screen.getByRole('button', { name: 'Open invite link' }))
    expect(await screen.findByRole('heading', { name: 'Join Lamplight' })).toBeInTheDocument()
  })

  it('keeps the invite, drops it from the address bar, and sends signed-out people to sign in', async () => {
    const user = userEvent.setup()
    const { router, container } = renderAt(`/join#token=${TOKEN}`, signedOut, {
      'POST /api/teams/invites/preview': () => ({ body: makePreview() }),
    })
    expect(await screen.findByRole('heading', { name: 'Join Lamplight' })).toBeInTheDocument()
    expect(screen.getByText('Lina Haddad leads this team for Build Night Beirut.')).toBeVisible()
    expect(screen.getByText('3 of 6 places taken.')).toBeVisible()
    expect(readPendingInvite()).toBe(TOKEN)
    expect(router.state.location.hash).toBe('')
    expect((await axePage(container)).violations).toEqual([])

    await user.click(screen.getByRole('button', { name: 'Sign in to join' }))
    expect(router.state.location.pathname).toBe('/sign-in')
    // `next` is the plain page: the token never goes into a URL.
    expect(router.state.location.search).toBe('?next=%2Fjoin')
  })

  it('after sign-in, picks up the stored invite and joins the team', async () => {
    savePendingInvite(TOKEN)
    const user = userEvent.setup()
    const { mock, router } = renderAt('/join', signedIn(), {
      'POST /api/teams/invites/preview': () => ({ body: makePreview() }),
      'POST /api/teams/invites/accept': () => ({ body: { team_id: 'team-1', joined: true } }),
      'GET /api/teams/team-1': () => ({ body: makeTeam() }),
    })
    const join = await screen.findByRole('button', { name: 'Join team' })
    // Who is on it already: the leader by name, the others only as initials.
    expect(screen.getByRole('img', { name: 'Lina Haddad and 2 others' })).toBeVisible()
    await user.click(join)
    expect(await screen.findByText('You’ve joined the team.')).toBeVisible()
    expect(router.state.location.pathname).toBe('/teams/team-1')
    expect(callTo(mock, '/api/teams/invites/accept').body).toEqual({ token: TOKEN })
    expect(localStorage.getItem(PENDING_INVITE_KEY)).toBeNull()
  })

  it('shows the API’s words when the invite is for another address', async () => {
    savePendingInvite(TOKEN)
    const user = userEvent.setup()
    const message = 'This invite was sent to g***@example.org. Sign in with that address.'
    renderAt('/join', signedIn(), {
      'POST /api/teams/invites/preview': () => ({
        body: makePreview({ kind: 'email', sent_to: 'g***@example.org' }),
      }),
      'POST /api/teams/invites/accept': () => ({
        status: 403,
        body: { detail: { code: 'invite_wrong_account', message } },
      }),
    })
    expect(await screen.findByText(/This invite was sent to g\*\*\*@example.org/)).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Join team' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(message)
  })

  it('says plainly when the invite no longer works, and can forget it', async () => {
    savePendingInvite(TOKEN)
    const user = userEvent.setup()
    renderAt('/join', signedIn(), {
      'POST /api/teams/invites/preview': () => ({
        status: 410,
        body: { detail: { code: 'invite_invalid', message: 'This invite doesn’t work any more.' } },
      }),
    })
    expect(
      await screen.findByRole('heading', { name: "This invite doesn't work" }),
    ).toBeInTheDocument()
    // It can never work, so it is forgotten at once, before anyone clicks anything.
    expect(readPendingInvite()).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Forget this invite' }))
    expect(screen.getByRole('heading', { name: 'Open the link from your invite' })).toBeVisible()
  })

  it('keeps an invite at most 24 hours, and never past its own expiry', async () => {
    const now = Date.now()
    savePendingInvite(TOKEN, { now })
    const stored = () =>
      JSON.parse(localStorage.getItem(PENDING_INVITE_KEY) ?? '{}') as {
        expiresAt: number
      }
    expect(stored().expiresAt).toBe(now + MAX_KEEP_MS)
    expect(readPendingInvite(now + MAX_KEEP_MS - 1)).toBe(TOKEN)
    expect(readPendingInvite(now + MAX_KEEP_MS)).toBeNull()
    expect(localStorage.getItem(PENDING_INVITE_KEY)).toBeNull()

    // The page learns the invite's own expiry from the preview and shortens the wait to it.
    savePendingInvite(TOKEN)
    const soon = new Date(Date.now() + 60 * 60 * 1000).toISOString()
    renderAt('/join', signedIn(), {
      'POST /api/teams/invites/preview': () => ({ body: makePreview({ expires_at: soon }) }),
    })
    await screen.findByRole('heading', { name: 'Join Lamplight' })
    await vi.waitFor(() => {
      expect(stored().expiresAt).toBe(Date.parse(soon))
    })
    // A dismissed invite is never brought back by a late preview.
    localStorage.clear()
    savePendingInvite(TOKEN, { expiresAt: soon, onlyIfKept: true })
    expect(readPendingInvite()).toBeNull()
  })

  it('ignores junk or an old format in storage', () => {
    localStorage.setItem(PENDING_INVITE_KEY, TOKEN)
    expect(readPendingInvite()).toBeNull()
  })

  it.each([
    [409, 'already_on_team', true],
    [409, 'registration_closed', true],
    [410, 'invite_invalid', true],
    [409, 'team_full', false],
    [403, 'invite_wrong_account', false],
  ])('after a %i %s on joining, forgets the invite: %s', async (status, code, forgets) => {
    savePendingInvite(TOKEN)
    const user = userEvent.setup()
    renderAt('/join', signedIn(), {
      'POST /api/teams/invites/preview': () => ({ body: makePreview() }),
      'POST /api/teams/invites/accept': () => ({
        status,
        body: { detail: { code, message: `The API says ${code}.` } },
      }),
    })
    await user.click(await screen.findByRole('button', { name: 'Join team' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(`The API says ${code}.`)
    expect(readPendingInvite()).toBe(forgets ? null : TOKEN)
  })

  it('is forgotten on sign-out', () => {
    savePendingInvite(TOKEN)
    localStorage.setItem('pathcreators-theme', 'dark')
    clearUntilSignOut()
    expect(readPendingInvite()).toBeNull()
    expect(localStorage.getItem('pathcreators-theme')).toBe('dark')
  })

  it('without an invite, says where to find one', async () => {
    const { container } = renderAt('/join', signedIn())
    expect(screen.getByRole('heading', { name: 'Open the link from your invite' })).toBeVisible()
    expect((await axePage(container)).violations).toEqual([])
  })
})

describe('your teams', () => {
  // Intake done, waiting for the event manager.
  const summary = makeSummary({
    my_intake: { status: 'complete', step: 4, steps: 4, next_field: null, editable: true },
    next_action: {
      kind: 'await_approval',
      label: 'Waiting for approval',
      href: '/teams/team-1#section-approval',
    },
  })
  const open = (overrides = {}) => ({
    event: { ...EVENT, id: 'ev-2', name: 'Build Night Amman' },
    max_teams: 10,
    teams: 4,
    full: false,
    my_team_id: null,
    ...overrides,
  })

  it('needs sign-in', () => {
    const { router } = renderAt('/teams', signedOut)
    return vi.waitFor(() => {
      expect(router.state.location.pathname).toBe('/sign-in')
    })
  })

  it('lists your teams and the events you can register for', async () => {
    const { container } = renderAt('/teams', signedIn(), {
      'GET /api/teams/mine': () => ({ body: [summary] }),
      'GET /api/teams/open-events': () => ({
        body: [
          open(),
          open({ event: { ...EVENT }, my_team_id: 'team-1' }),
          open({ event: { ...EVENT, id: 'ev-3', name: 'Full Night' }, full: true }),
        ],
      }),
    })
    // The soonest team is the "next step", with one primary button.
    const next = await screen.findByTestId('next-step')
    expect(within(next).getByRole('link', { name: 'Lamplight' })).toHaveAttribute(
      'href',
      '/teams/team-1',
    )
    expect(within(next).getByText('Waiting for approval', { selector: 'span' })).toBeVisible()
    expect(within(next).getByRole('link', { name: /Open your team page/ })).toHaveAttribute(
      'href',
      '/teams/team-1#section-approval',
    )
    const events = await screen.findByRole('list', { name: 'Events open for registration' })
    expect(
      within(events).getByRole('link', { name: 'Register a team for Build Night Amman' }),
    ).toHaveAttribute('href', '/teams/register/ev-2')
    // The event you already have a team for isn't offered again; a full one says so.
    expect(within(events).queryByText('Build Night Beirut')).toBeNull()
    expect(within(events).getByText('Full')).toBeVisible()
    expect((await axePage(container)).violations).toEqual([])
  })

  it('leads with the intake the API says is next, and how much is left', async () => {
    renderAt('/teams', signedIn(), {
      'GET /api/teams/mine': () => ({
        body: [
          makeSummary({
            my_intake: {
              status: 'in_progress',
              step: 3,
              steps: 4,
              next_field: 'device_os',
              editable: true,
            },
            next_action: {
              kind: 'continue_intake',
              label: 'Finish your intake',
              href: '/teams/team-1/intake',
            },
          }),
        ],
      }),
      'GET /api/teams/open-events': () => ({ body: [] }),
    })
    const next = await screen.findByTestId('next-step')
    expect(within(next).getByRole('heading', { name: 'Finish your intake' })).toBeVisible()
    expect(within(next).getByText(/2 answers left/)).toBeVisible()
    expect(within(next).getByRole('link', { name: /Finish your intake/ })).toHaveAttribute(
      'href',
      '/teams/team-1/intake',
    )
  })

  it('says what to do when you have no team yet', async () => {
    renderAt('/teams', signedIn(), {
      'GET /api/teams/mine': () => ({ body: [] }),
      'GET /api/teams/open-events': () => ({ body: [] }),
    })
    expect(await screen.findByText("You're not on a team yet")).toBeVisible()
    // The invite-link paste box is right here, not behind an empty page (#10).
    expect(screen.getByRole('textbox', { name: 'Invite link' })).toBeVisible()
    expect(await screen.findByText('No events to register for right now')).toBeVisible()
  })
})

describe('register a team', () => {
  const openEvents = () => ({
    body: [{ event: EVENT, max_teams: 10, teams: 1, full: false, my_team_id: null }],
  })

  it('checks the name, registers the team and opens its page', async () => {
    const user = userEvent.setup()
    const { mock, router, container } = renderAt('/teams/register/ev-1', signedIn(), {
      'GET /api/teams/open-events': openEvents,
      'POST /api/teams': () => ({ status: 201, body: makeTeam() }),
      'GET /api/teams/team-1': () => ({ body: makeTeam() }),
    })
    expect(await screen.findByRole('heading', { name: 'Register a team' })).toBeInTheDocument()
    expect(screen.getAllByText('Build Night Beirut')[0]).toBeVisible()
    expect(screen.getByRole('heading', { name: 'What happens next' })).toBeVisible()
    expect((await axePage(container)).violations).toEqual([])

    await user.click(screen.getByRole('button', { name: 'Register team' }))
    expect(screen.getByText('Add a name for your team, like “Lamplight”.')).toBeVisible()
    expect(callTo(mock, '/api/teams').count).toBe(0)

    await user.type(screen.getByRole('textbox', { name: /Team name/ }), '  Lamplight ')
    await user.click(screen.getByRole('checkbox', { name: "I'll build with Creator too" }))
    await user.click(screen.getByRole('button', { name: 'Register team' }))
    expect(await screen.findByText('Your team is registered.')).toBeVisible()
    expect(router.state.location.pathname).toBe('/teams/team-1')
    expect(callTo(mock, '/api/teams').body).toEqual({
      event_id: 'ev-1',
      name: 'Lamplight',
      is_builder: true,
    })
  })

  it('shows the API’s reason when you already have a team for the event', async () => {
    const user = userEvent.setup()
    const message = "You're already on a team for Build Night Beirut: Lamplight."
    renderAt('/teams/register/ev-1', signedIn(), {
      'GET /api/teams/open-events': openEvents,
      'POST /api/teams': () => ({
        status: 409,
        body: { detail: { code: 'already_on_team', message } },
      }),
    })
    await user.type(await screen.findByRole('textbox', { name: /Team name/ }), 'Second')
    await user.click(screen.getByRole('button', { name: 'Register team' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(message)
  })

  it('explains when the event is not open', async () => {
    renderAt('/teams/register/ev-404', signedIn(), {
      'GET /api/teams/open-events': openEvents,
    })
    expect(await screen.findByText(/This event isn't open for registration/)).toBeVisible()
  })
})
