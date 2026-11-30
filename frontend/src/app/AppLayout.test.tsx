import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { axePage } from '../test/axe'
import { THEME_STORAGE_KEY } from '../theme/theme'
import { AppLayout, MAIN_CONTENT_ID, PATHFINDER_URL } from './AppLayout'
import { UNTIL_SIGN_OUT_PREFIX } from './auth/session'
import { callTo, CSRF, signedIn, signedOut, stubApi } from './auth/testing'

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

function renderShell(path = '/', client?: QueryClient) {
  const router = createMemoryRouter(
    [
      {
        path: '/',
        element: (
          <AppLayout
            items={[
              { id: 'home', label: 'Home', to: '/', order: 0, end: true },
              { id: 'events', label: 'Events', to: '/events', order: 10 },
            ]}
          />
        ),
        children: [
          { index: true, element: <h1>Home page</h1> },
          { path: 'events', element: <h1>Events page</h1> },
          { path: 'events/archive', element: <h1>Events page</h1> },
          { path: 'account', element: <h1>Account page</h1> },
          { path: 'sign-in', element: <h1>Sign-in page</h1> },
          { path: 'teams/lamplight', element: <LoadsThenNamesItself /> },
        ],
      },
    ],
    { initialEntries: [path] },
  )
  const app = <RouterProvider router={router} />
  return {
    router,
    ...render(client ? <QueryClientProvider client={client}>{app}</QueryClientProvider> : app),
  }
}

beforeEach(() => {
  stubApi(signedOut)
})
afterEach(() => {
  vi.unstubAllGlobals()
})

describe('<AppLayout> (the shell)', () => {
  it('shows the plain-text wordmark and no logo image', () => {
    renderShell()
    const banner = screen.getByRole('banner')
    expect(within(banner).getByRole('link', { name: 'PathCreators' })).toHaveAttribute('href', '/')
    expect(within(banner).queryByRole('img')).not.toBeInTheDocument()
  })

  it('links back to Pathfinder (D-13)', () => {
    renderShell()
    expect(screen.getByRole('link', { name: 'Pathfinder' })).toHaveAttribute('href', PATHFINDER_URL)
    expect(PATHFINDER_URL).toBe('https://pathfinder.faithtech.com')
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

  it('marks the current page in the navigation', () => {
    renderShell('/events')
    const nav = within(screen.getByRole('navigation', { name: 'Main' }))
    expect(nav.getByRole('link', { name: 'Events' })).toHaveAttribute('aria-current', 'page')
    expect(nav.getByRole('link', { name: 'Home' })).not.toHaveAttribute('aria-current')
  })

  it('toggles between dark and light and remembers the choice', async () => {
    renderShell()
    expect(document.documentElement).toHaveClass('dark')
    // One switch for phones (beside the menu button) and one for wider screens (after the
    // navigation); CSS shows one of them. They share the theme.
    const [phoneSwitch, wideSwitch] = screen.getAllByRole('button', {
      name: 'Switch to light theme',
    })
    expect(wideSwitch).toBeDefined()
    await userEvent.click(phoneSwitch as HTMLElement)
    expect(document.documentElement).toHaveClass('light')
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe('light')
    expect(screen.getAllByRole('button', { name: 'Switch to dark theme' })).toHaveLength(2)
    await userEvent.click(
      screen.getAllByRole('button', { name: 'Switch to dark theme' })[1] as HTMLElement,
    )
    expect(document.documentElement).toHaveClass('dark')
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark')
  })

  it('opens and closes the phone menu with the button, a link or Escape', async () => {
    renderShell()
    const menu = screen.getByRole('button', { name: 'Menu' })
    const region = document.getElementById('site-menu')
    expect(menu).toHaveAttribute('aria-controls', 'site-menu')
    expect(menu).toHaveAttribute('aria-expanded', 'false')
    expect(region).toHaveClass('hidden')

    await userEvent.click(menu)
    expect(menu).toHaveAttribute('aria-expanded', 'true')
    expect(region).not.toHaveClass('hidden')

    await userEvent.click(screen.getByRole('link', { name: 'Events' }))
    expect(menu).toHaveAttribute('aria-expanded', 'false')
    expect(screen.getByRole('heading', { name: 'Events page' })).toBeInTheDocument()

    await userEvent.click(menu)
    await userEvent.keyboard('{Escape}')
    expect(menu).toHaveAttribute('aria-expanded', 'false')
    expect(menu).toHaveFocus()
  })

  it('closes the phone menu on browser back and forward', async () => {
    const { router } = renderShell()
    const menu = screen.getByRole('button', { name: 'Menu' })
    await userEvent.click(menu)
    await userEvent.click(screen.getByRole('link', { name: 'Events' }))
    await userEvent.click(menu)
    expect(menu).toHaveAttribute('aria-expanded', 'true')
    await act(() => router.navigate(-1))
    expect(screen.getByRole('heading', { name: 'Home page' })).toBeInTheDocument()
    expect(menu).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(menu)
    await act(() => router.navigate(1))
    expect(screen.getByRole('heading', { name: 'Events page' })).toBeInTheDocument()
    expect(menu).toHaveAttribute('aria-expanded', 'false')
  })

  it('offers sign-in when nobody is signed in, coming back to this page', async () => {
    renderShell('/events')
    const link = await screen.findByRole('link', { name: 'Sign in' })
    expect(link).toHaveAttribute('href', '/sign-in?next=%2Fevents')
  })

  it('shows who is signed in, with their role, linking to their account', async () => {
    stubApi(signedIn({ roles: ['event-manager', 'participant'] }))
    renderShell()
    const me = await screen.findByTestId('current-user')
    expect(me).toHaveTextContent('Maya Cohen')
    expect(me).toHaveTextContent('Event manager')
    expect(me).toHaveAttribute('href', '/account')
    expect(screen.queryByRole('link', { name: 'Sign in' })).not.toBeInTheDocument()
  })

  it('signs out with the CSRF token and goes to the sign-in page', async () => {
    const api = stubApi(signedIn(), { 'POST /api/auth/sign-out': () => ({ body: signedOut }) })
    localStorage.setItem(`${UNTIL_SIGN_OUT_PREFIX}pending-invite`, '{}')
    localStorage.setItem(THEME_STORAGE_KEY, 'dark')
    const { router } = renderShell()
    await userEvent.click(await screen.findByRole('button', { name: 'Sign out' }))
    expect(await screen.findByRole('heading', { name: 'Sign-in page' })).toBeInTheDocument()
    expect(router.state.location.state).toEqual({ signedOut: true })
    expect(callTo(api, '/api/auth/sign-out').headers.get('X-CSRF-Token')).toBe(CSRF)
    // What belongs to the signed-in person goes; the theme stays.
    expect(localStorage.getItem(`${UNTIL_SIGN_OUT_PREFIX}pending-invite`)).toBeNull()
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark')
  })

  it('signing out drops everything cached for that account', async () => {
    stubApi(signedIn(), { 'POST /api/auth/sign-out': () => ({ body: signedOut }) })
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    client.setQueryData(['intake', 'team-1', 'members'], { needs: 'private' })
    renderShell('/', client)
    await userEvent.click(await screen.findByRole('button', { name: 'Sign out' }))
    expect(await screen.findByRole('heading', { name: 'Sign-in page' })).toBeInTheDocument()
    await vi.waitFor(() => {
      expect(client.getQueryData(['intake', 'team-1', 'members'])).toBeUndefined()
    })
    expect(client.getQueryData(['auth', 'session'])).toEqual(signedOut)
  })

  it('says so after a sign-in replaced a different account', async () => {
    stubApi(signedIn())
    const { router, container } = renderShell()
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

  it('puts the phone menu right after its button, so Tab goes into it', () => {
    renderShell()
    const menu = screen.getByRole('button', { name: 'Menu' })
    const region = document.getElementById('site-menu')
    expect(region).not.toBeNull()
    expect(menu.compareDocumentPosition(region as HTMLElement)).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    )
  })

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
    const events = screen.getByRole('link', { name: 'Events' })
    await user.click(events)
    await waitFor(() => {
      expect(said).toEqual(['Events page'])
    })
    expect(screen.getByRole('main')).toHaveFocus()
    await waitFor(
      () => {
        expect(announcer).toBeEmptyDOMElement()
      },
      { timeout: 3000 },
    )
    // Only the query changing (an intake step) is left to the page.
    events.focus()
    await act(() => router.navigate('/events?step=2'))
    expect(events).toHaveFocus()
  })

  it('says the name again for a page with the same heading', async () => {
    const user = userEvent.setup()
    const { router } = renderShell('/')
    const said = recordAnnouncements()
    await user.click(screen.getByRole('link', { name: 'Events' }))
    await waitFor(() => {
      expect(said).toEqual(['Events page'])
    })
    await act(() => router.navigate('/events/archive'))
    await waitFor(() => {
      expect(said).toEqual(['Events page', 'Events page'])
    })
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

  it('has no axe violations when signed in', async () => {
    stubApi(signedIn())
    const { container } = renderShell()
    await screen.findByTestId('current-user')
    expect(await axePage(container)).toHaveNoViolations()
    await userEvent.click(screen.getByRole('button', { name: 'Menu' }))
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('has no axe violations (closed and open menu)', async () => {
    const { container } = renderShell()
    expect(await axePage(container)).toHaveNoViolations()
    await userEvent.click(screen.getByRole('button', { name: 'Menu' }))
    expect(await axePage(container)).toHaveNoViolations()
  })
})
