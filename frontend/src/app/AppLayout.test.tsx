import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider, type RouteObject } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { homeTeam, leaderHome, managerHome } from '../features/home/testing'
import { axePage } from '../test/axe'
import { THEME_STORAGE_KEY } from '../theme/theme'
import { AppLayout, MAIN_CONTENT_ID, PATHFINDER_URL } from './AppLayout'
import { SESSION_QUERY_KEY, UNTIL_SIGN_OUT_PREFIX } from './auth/session'
import { callTo, CSRF, signedIn, signedOut, stubApi } from './auth/testing'
import type { NavItem } from './nav'

/** Like a team page: a loading heading while its (slow, 2 s) request runs, then the team. */
function LoadsThenNamesItself() {
  const team = useQuery({
    queryKey: ['slow-team'],
    queryFn: () =>
      new Promise<string>((resolve) => {
        setTimeout(() => {
          resolve('Lamplight')
        }, 2000)
      }),
  })
  return <h1>{team.data ?? 'Your team page'}</h1>
}

/** Every non-empty text the route announcer says, in order. */
function recordAnnouncements(): string[] {
  const said: string[] = []
  const announcer = screen.getByTestId('route-announcer')
  new MutationObserver(() => {
    const text = announcer.textContent
    if (text) said.push(text)
  }).observe(announcer, { childList: true, characterData: true, subtree: true })
  return said
}

const ITEMS: NavItem[] = [
  { id: 'home', label: 'Home', to: '/', order: 0, end: true },
  { id: 'teams', label: 'Your teams', to: '/teams', order: 10 },
  {
    id: 'console',
    label: 'Console',
    to: '/console',
    order: 30,
    group: 'manage',
    roles: ['event-manager'],
  },
  {
    id: 'events',
    label: 'Events',
    to: '/events',
    order: 40,
    group: 'manage',
    roles: ['event-manager'],
  },
  {
    id: 'status',
    label: 'System status',
    to: '/status',
    order: 80,
    group: 'admin',
    roles: ['admin'],
  },
]

const PAGES: RouteObject[] = [
  { index: true, element: <h1>Home page</h1> },
  { path: 'teams', element: <h1>Your teams page</h1> },
  { path: 'events', element: <h1>Events page</h1> },
  { path: 'events/archive', element: <h1>Events page</h1> },
  { path: 'console', element: <h1>Console page</h1> },
  { path: 'account', element: <h1>Account page</h1> },
  { path: 'sign-in', element: <h1>Sign-in page</h1> },
  { path: 'how-this-was-built', element: <h1>How it was built</h1> },
  { path: 'bare', element: <h1>A page with its own frame</h1>, handle: { shell: 'none' } },
  { path: 'teams/lamplight', element: <LoadsThenNamesItself /> },
]

function renderShell(path = '/', client?: QueryClient, items: NavItem[] = ITEMS) {
  const router = createMemoryRouter(
    [{ path: '/', element: <AppLayout items={items} />, children: PAGES }],
    { initialEntries: [path] },
  )
  const app = <RouterProvider router={router} />
  return {
    router,
    ...render(client ? <QueryClientProvider client={client}>{app}</QueryClientProvider> : app),
  }
}

/** The signed-in sidebar has loaded (the account block shows the person). */
async function accountButton(name = 'Maya Cohen') {
  return screen.findByRole('button', { name: new RegExp(name) })
}

beforeEach(() => {
  stubApi(signedOut)
})
afterEach(() => {
  vi.unstubAllGlobals()
})

describe('<AppLayout>, signed out (the public layout)', () => {
  it('shows the wordmark as a link home, with no logo image', () => {
    renderShell()
    const banner = screen.getByRole('banner')
    expect(within(banner).getByRole('link', { name: 'PathCreators' })).toHaveAttribute('href', '/')
    expect(within(banner).queryByRole('img')).not.toBeInTheDocument()
  })

  it('links back to Pathfinder (D-13) and to how it was built, in the top bar and footer', async () => {
    renderShell('/events')
    const banner = within(screen.getByRole('banner'))
    expect(banner.getByRole('link', { name: 'Pathfinder' })).toHaveAttribute('href', PATHFINDER_URL)
    expect(PATHFINDER_URL).toBe('https://pathfinder.faithtech.com')
    expect(banner.getByRole('link', { name: 'How it was built' })).toHaveAttribute(
      'href',
      '/how-this-was-built',
    )
    const footer = within(screen.getByRole('contentinfo'))
    expect(footer.getByRole('link', { name: 'Privacy' })).toHaveAttribute('href', '/privacy')
    expect(footer.getByRole('link', { name: 'FaithTech Pathfinder' })).toHaveAttribute(
      'href',
      PATHFINDER_URL,
    )
    // The user guide: static pages at /guide/, a plain link (not a route).
    expect(banner.getByRole('link', { name: 'Guide' })).toHaveAttribute('href', '/guide/')
    expect(footer.getByRole('link', { name: 'Guide' })).toHaveAttribute('href', '/guide/')
    // Sign in comes back to this page.
    expect(await banner.findByRole('link', { name: 'Sign in' })).toHaveAttribute(
      'href',
      '/sign-in?next=%2Fevents',
    )
  })

  it('starts with a skip link to the main content', async () => {
    renderShell()
    await userEvent.tab()
    const skip = screen.getByRole('link', { name: 'Skip to main content' })
    expect(skip).toHaveFocus()
    expect(skip).toHaveAttribute('href', `#${MAIN_CONTENT_ID}`)
    const main = screen.getByRole('main')
    expect(main).toHaveAttribute('id', MAIN_CONTENT_ID)
    expect(main).toHaveAttribute('tabindex', '-1')
  })

  it('toggles between dark and light and remembers the choice', async () => {
    renderShell()
    expect(document.documentElement).toHaveClass('dark')
    await userEvent.click(screen.getByRole('button', { name: 'Switch to light theme' }))
    expect(document.documentElement).toHaveClass('light')
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe('light')
    await userEvent.click(screen.getByRole('button', { name: 'Switch to dark theme' }))
    expect(document.documentElement).toHaveClass('dark')
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark')
  })

  it('shows no app navigation and no Sign in on the sign-in page itself', async () => {
    renderShell('/sign-in')
    await screen.findByRole('heading', { name: 'Sign-in page' })
    await waitFor(() => {
      expect(screen.queryByRole('link', { name: 'Sign in' })).not.toBeInTheDocument()
    })
    expect(screen.queryByRole('link', { name: 'Console' })).not.toBeInTheDocument()
  })

  it('has no axe violations', async () => {
    const { container } = renderShell()
    await screen.findByRole('link', { name: 'Sign in' })
    expect(await axePage(container)).toHaveNoViolations()
  })
})

describe('<AppLayout>, signed in (the sidebar)', () => {
  it('groups the nav by role and marks the current page', async () => {
    stubApi(signedIn({ roles: ['admin', 'event-manager', 'participant'] }), managerHome())
    renderShell('/events')
    await accountButton()
    const nav = within(screen.getByRole('navigation', { name: 'Main' }))
    expect(nav.getAllByRole('link').map((a) => a.textContent)).toEqual([
      'Home',
      'Your teams',
      'Console',
      'Events',
      'System status',
    ])
    expect(nav.getByText('Manage')).toBeInTheDocument()
    expect(nav.getByText('Admin')).toBeInTheDocument()
    expect(nav.getByRole('link', { name: 'Events' })).toHaveAttribute('aria-current', 'page')
    expect(nav.getByRole('link', { name: 'Home' })).not.toHaveAttribute('aria-current')
  })

  it('hides groups and items the person has no role for', async () => {
    stubApi(signedIn(), leaderHome())
    renderShell()
    await accountButton()
    const nav = within(screen.getByRole('navigation', { name: 'Main' }))
    expect(nav.getAllByRole('link').map((a) => a.textContent)).toEqual(['Home', 'Your teams'])
    expect(nav.queryByText('Manage')).not.toBeInTheDocument()
  })

  it('shows a nav badge from the item’s hook, said as words', async () => {
    stubApi(signedIn({ roles: ['event-manager', 'participant'] }))
    renderShell('/', undefined, [
      { id: 'console', label: 'Console', to: '/console', order: 1, useBadge: () => 3 },
    ])
    await accountButton()
    const link = screen.getByRole('link', { name: /Console/ })
    expect(link).toHaveTextContent('Console3 need you')
  })

  it('names a team leader as a team leader, not a participant', async () => {
    stubApi(signedIn(), leaderHome())
    renderShell()
    const account = await accountButton()
    await waitFor(() => {
      expect(account).toHaveTextContent('Team leader')
    })
  })

  it('names a builder, and someone on a team who doesn’t build', async () => {
    const builder = leaderHome(homeTeam({ my_role: 'member' }))
    stubApi(signedIn(), builder)
    const first = renderShell()
    await waitFor(async () => {
      expect(await accountButton()).toHaveTextContent('Builder')
    })
    first.unmount()
    stubApi(signedIn(), leaderHome(homeTeam({ my_role: 'member', is_builder: false })))
    renderShell()
    await waitFor(async () => {
      expect(await accountButton()).toHaveTextContent('Team member')
    })
  })

  it('names managers from the session', async () => {
    stubApi(signedIn({ roles: ['event-manager', 'participant'] }), managerHome())
    renderShell()
    expect(await accountButton()).toHaveTextContent('Organiser')
  })

  it('opens the account menu: account, theme and sign out', async () => {
    stubApi(signedIn(), leaderHome())
    const { router } = renderShell()
    await userEvent.click(await accountButton())
    const menu = within(await screen.findByRole('menu'))
    expect(menu.getByText('maya@example.org')).toBeInTheDocument()
    expect(menu.queryByRole('menuitem', { name: 'System status' })).not.toBeInTheDocument()
    await userEvent.click(menu.getByRole('menuitemradio', { name: 'Light' }))
    expect(document.documentElement).toHaveClass('light')
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe('light')
    await userEvent.click(menu.getByRole('menuitem', { name: 'Account' }))
    expect(router.state.location.pathname).toBe('/account')
  })

  it('offers admins the system status from the account menu', async () => {
    stubApi(signedIn({ roles: ['admin', 'participant'] }), managerHome())
    renderShell()
    await userEvent.click(await accountButton())
    expect(await screen.findByRole('menuitem', { name: 'System status' })).toHaveAttribute(
      'href',
      '/status',
    )
  })

  it('signs out with the CSRF token and goes to the sign-in page', async () => {
    const api = stubApi(signedIn(), {
      ...leaderHome(),
      'POST /api/auth/sign-out': () => ({ body: signedOut }),
    })
    localStorage.setItem(`${UNTIL_SIGN_OUT_PREFIX}pending-invite`, '{}')
    localStorage.setItem(THEME_STORAGE_KEY, 'dark')
    const { router } = renderShell()
    await userEvent.click(await accountButton())
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Sign out' }))
    expect(await screen.findByRole('heading', { name: 'Sign-in page' })).toBeInTheDocument()
    expect(router.state.location.state).toEqual({ signedOut: true })
    expect(callTo(api, '/api/auth/sign-out').headers.get('X-CSRF-Token')).toBe(CSRF)
    // What belongs to the signed-in person goes; the theme stays.
    expect(localStorage.getItem(`${UNTIL_SIGN_OUT_PREFIX}pending-invite`)).toBeNull()
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark')
    // Signed out, the page is in the public layout again.
    expect(screen.queryByRole('navigation', { name: 'Main' })).toBeInTheDocument()
    expect(screen.getByRole('contentinfo')).toBeInTheDocument()
  })

  it('signing out drops everything cached for that account', async () => {
    stubApi(signedIn(), { 'POST /api/auth/sign-out': () => ({ body: signedOut }) })
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    client.setQueryData(['intake', 'team-1', 'members'], { needs: 'private' })
    renderShell('/', client)
    await userEvent.click(await accountButton())
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Sign out' }))
    expect(await screen.findByRole('heading', { name: 'Sign-in page' })).toBeInTheDocument()
    await vi.waitFor(() => {
      expect(client.getQueryData(['intake', 'team-1', 'members'])).toBeUndefined()
    })
    expect(client.getQueryData(['auth', 'session'])).toEqual(signedOut)
  })

  it('says when signing out failed', async () => {
    stubApi(signedIn(), { 'POST /api/auth/sign-out': () => ({ status: 503, body: {} }) })
    renderShell()
    await userEvent.click(await accountButton())
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Sign out' }))
    expect(await screen.findByText("We couldn't sign you out. Try again.")).toBeInTheDocument()
  })

  it('collapses the sidebar to a rail and remembers it', async () => {
    stubApi(signedIn(), leaderHome())
    const { unmount } = renderShell()
    await accountButton()
    await userEvent.click(screen.getByRole('button', { name: 'Collapse sidebar' }))
    expect(screen.getByRole('button', { name: 'Expand sidebar' })).toBeInTheDocument()
    // The rail still names every link, and the account.
    const nav = within(screen.getByRole('navigation', { name: 'Main' }))
    expect(nav.getByRole('link', { name: 'Your teams' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Account: Maya Cohen' })).toBeInTheDocument()
    unmount()
    renderShell()
    expect(await screen.findByRole('button', { name: 'Expand sidebar' })).toBeInTheDocument()
  })

  it('opens the phone menu as a sheet; a link or Escape closes it', async () => {
    stubApi(signedIn(), leaderHome())
    renderShell()
    await accountButton()
    const open = screen.getByRole('button', { name: 'Open menu' })
    expect(open).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(open)
    const sheet = within(await screen.findByRole('dialog', { name: 'Menu' }))
    expect(open).toHaveAttribute('aria-expanded', 'true')
    await userEvent.click(sheet.getByRole('link', { name: 'Your teams' }))
    expect(await screen.findByRole('heading', { name: 'Your teams page' })).toBeInTheDocument()
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    })

    await userEvent.click(open)
    await screen.findByRole('dialog', { name: 'Menu' })
    await userEvent.keyboard('{Escape}')
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    })
    await waitFor(() => {
      expect(open).toHaveFocus()
    })
  })

  it.each([
    ['an admin', signedIn({ roles: ['admin', 'participant'] }), managerHome(), 'admin'],
    [
      'an organiser',
      signedIn({ roles: ['event-manager', 'participant'] }),
      managerHome(),
      'organiser',
    ],
    ['a team leader', signedIn(), leaderHome(), 'team-leader'],
    [
      'a builder',
      signedIn(),
      leaderHome(homeTeam({ my_role: 'member', is_builder: true })),
      'builder',
    ],
    [
      'a team member who is not a builder',
      signedIn(),
      leaderHome(homeTeam({ my_role: 'member', is_builder: false })),
      'team-member',
    ],
  ])(
    'the sidebar and account menu open the help guide for %s',
    async (_who, session, home, tutorial) => {
      stubApi(session, home)
      renderShell()
      const href = `/guide/tutorials/${tutorial}.html`
      await waitFor(() => {
        expect(screen.getByRole('link', { name: 'Help guide' })).toHaveAttribute('href', href)
      })
      await userEvent.click(await accountButton())
      const menu = within(await screen.findByRole('menu'))
      expect(menu.getByRole('menuitem', { name: 'Help guide' })).toHaveAttribute('href', href)
    },
  )

  it('sends someone with no team yet to the start of the guide', async () => {
    stubApi(signedIn(), leaderHome(null))
    renderShell()
    await accountButton()
    await waitFor(() => {
      expect(screen.getByRole('link', { name: 'Help guide' })).toHaveAttribute('href', '/guide/')
    })
  })

  it('links back to Pathfinder from the sidebar', async () => {
    stubApi(signedIn(), leaderHome())
    renderShell()
    await accountButton()
    expect(screen.getByRole('link', { name: 'Pathfinder' })).toHaveAttribute('href', PATHFINDER_URL)
  })

  it('says so after a sign-in replaced a different account', async () => {
    stubApi(signedIn(), leaderHome())
    const { router, container } = renderShell()
    await accountButton()
    await act(() =>
      router.navigate('/events', { state: { accountSwitch: { from: 'Maya Cohen', to: 'Sam' } } }),
    )
    expect(screen.getByText(/You switched accounts/)).toHaveTextContent(
      "You switched accounts: you're now signed in as Sam, not Maya Cohen.",
    )
    expect(await axePage(container)).toHaveNoViolations()
    await act(() => router.navigate('/'))
    expect(screen.queryByText(/You switched accounts/)).not.toBeInTheDocument()
  })

  it('has no axe violations (sidebar, open account menu, open phone sheet)', async () => {
    stubApi(signedIn({ roles: ['admin', 'event-manager', 'participant'] }), managerHome())
    const { container } = renderShell()
    await userEvent.click(await accountButton())
    await screen.findByRole('menu')
    expect(await axePage(container)).toHaveNoViolations()
    await userEvent.keyboard('{Escape}')
    await userEvent.click(screen.getByRole('button', { name: 'Open menu' }))
    await screen.findByRole('dialog', { name: 'Menu' })
    expect(await axePage(document.body)).toHaveNoViolations()
  })
})

describe('<AppLayout> frames chosen per page', () => {
  it('keeps public pages public for signed-in people', async () => {
    stubApi(signedIn(), leaderHome())
    renderShell('/how-this-was-built')
    await screen.findByRole('heading', { name: 'How it was built' })
    await waitFor(() => {
      expect(screen.getByRole('contentinfo')).toBeInTheDocument()
    })
    expect(screen.queryByRole('button', { name: 'Open menu' })).not.toBeInTheDocument()
  })

  it('draws no frame for a page that brings its own (`handle.shell: none`)', async () => {
    renderShell('/bare')
    expect(await screen.findByRole('heading', { name: 'A page with its own frame' })).toBeVisible()
    expect(screen.queryByRole('banner')).not.toBeInTheDocument()
    expect(screen.queryByRole('main')).not.toBeInTheDocument()
  })
})

describe('<AppLayout> page changes (RouteAnnouncer)', () => {
  it('names the tab after the page, and keeps it current as the page loads', async () => {
    const { router } = renderShell('/events')
    await waitFor(() => {
      expect(document.title).toBe('Events page · PathCreators')
    })
    await act(() => router.navigate('/'))
    await waitFor(() => {
      expect(document.title).toBe('Home page · PathCreators')
    })
  })

  it('after the person moves to another page, focuses it, says its name once, then empties', async () => {
    const user = userEvent.setup()
    const { router } = renderShell('/')
    const announcer = screen.getByTestId('route-announcer')
    expect(announcer).toHaveAttribute('aria-live', 'polite')
    // Outside main, so reading the page doesn't repeat the name.
    expect(screen.getByRole('main')).not.toContainElement(announcer)
    // Arriving is not announced: the browser already does that for a page load.
    expect(announcer).toBeEmptyDOMElement()
    const said = recordAnnouncements()
    const link = within(screen.getByRole('banner')).getByRole('link', { name: 'How it was built' })
    await user.click(link)
    await waitFor(() => {
      expect(said).toEqual(['How it was built'])
    })
    expect(screen.getByRole('main')).toHaveFocus()
    await waitFor(
      () => {
        expect(announcer).toBeEmptyDOMElement()
      },
      { timeout: 3000 },
    )
    // Only the query changing (an intake step) is left to the page.
    link.focus()
    await act(() => router.navigate('/how-this-was-built?step=2'))
    expect(link).toHaveFocus()
  })

  it('says the name again for a page with the same heading', async () => {
    const user = userEvent.setup()
    const { router } = renderShell('/')
    const said = recordAnnouncements()
    await user.keyboard('{Shift}')
    await act(() => router.navigate('/events'))
    await waitFor(() => {
      expect(said).toEqual(['Events page'])
    })
    await act(() => router.navigate('/events/archive'))
    await waitFor(() => {
      expect(said).toEqual(['Events page', 'Events page'])
    })
  })

  it('still announces the page after signing in swaps the frame', async () => {
    const user = userEvent.setup()
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const { router } = renderShell('/sign-in', client)
    await screen.findByRole('heading', { name: 'Sign-in page' })
    const said = recordAnnouncements()
    await user.keyboard('{Shift}')
    stubApi(signedIn(), leaderHome())
    await act(async () => {
      client.setQueryData(SESSION_QUERY_KEY, signedIn())
      await router.navigate('/events')
    })
    await waitFor(() => {
      expect(said).toEqual(['Events page'])
    })
    expect(screen.getByRole('main')).toHaveFocus()
    expect(document.title).toBe('Events page · PathCreators')
  })

  it('waits for a slow page to load, and says its name, not its loading heading', async () => {
    const user = userEvent.setup()
    const { router } = renderShell('/')
    const said = recordAnnouncements()
    await user.keyboard('{Shift}')
    await act(() => router.navigate('/teams/lamplight'))
    await waitFor(
      () => {
        expect(said).toEqual(['Lamplight'])
      },
      { timeout: 6000 },
    )
    expect(document.title).toBe('Lamplight · PathCreators')
  }, 10_000)

  it('treats a redirect before the person has done anything as part of arriving', async () => {
    const { router } = renderShell('/')
    const said = recordAnnouncements()
    // A signed-out link to a protected page sends you to sign-in as the app opens.
    await act(() => router.navigate('/sign-in', { replace: true }))
    await waitFor(() => {
      expect(document.title).toBe('Sign-in page · PathCreators')
    })
    await new Promise((done) => setTimeout(done, 700))
    expect(said).toEqual([])
    expect(screen.getByRole('main')).not.toHaveFocus()
    expect(document.body).toHaveFocus()
  })
})
