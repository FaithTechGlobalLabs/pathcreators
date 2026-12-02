import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { applyRouteGuards } from '../../app/auth/guards'
import {
  callTo,
  CSRF,
  problem,
  signedIn,
  signedOut,
  stubApi,
  type Reply,
} from '../../app/auth/testing'
import { AppLayout } from '../../app/AppLayout'
import { toast } from '../../components/ui/toast'
import { axePage } from '../../test/axe'
import { homeTeam, leaderHome } from '../home/testing'
import { signInWithCode, signInWithLink } from './api'
import { routes } from './routes'

afterEach(() => {
  vi.unstubAllGlobals()
  window.history.replaceState(null, '', '/')
})

function renderAt(path: string, state?: unknown) {
  const router = createMemoryRouter(
    [
      ...applyRouteGuards(routes, []),
      { index: true, element: <h1>Home page</h1> },
      { path: 'teams/:id', element: <h1>Team page</h1> },
    ],
    {
      initialEntries: [
        {
          pathname: path.split('?')[0],
          search: path.split('?')[1] ? `?${path.split('?')[1]}` : '',
          state,
        },
      ],
    },
  )
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <div>
        <RouterProvider router={router} />
      </div>
    </QueryClientProvider>,
  )
  return { router, client, ...view }
}

const signInOk = (): Reply => ({ body: { ...signedIn(), next: null } })

describe('sign-in page', () => {
  it('email, then "check your email", then the code signs you in and takes you back', async () => {
    const api = stubApi(signedOut, {
      'POST /api/auth/sign-in': () => ({ status: 202, body: { status: 'check_email' } }),
      'POST /api/auth/sign-in/code': signInOk,
    })
    const { router, container } = renderAt('/sign-in?next=/teams/7')
    expect(await screen.findByRole('heading', { name: 'Sign in to PathCreators' })).toBeVisible()
    expect(await axePage(container)).toHaveNoViolations()

    await userEvent.type(screen.getByRole('textbox', { name: 'Email address' }), 'maya@example.org')
    await userEvent.click(screen.getByRole('button', { name: 'Email me a code' }))

    expect(await screen.findByRole('heading', { name: 'Check your email' })).toBeVisible()
    expect(screen.getByText('maya@example.org')).toBeInTheDocument()
    // Six boxes in one named group; the first takes focus and keeps the phone's code autofill.
    expect(screen.getByRole('group', { name: '6-digit code' })).toBeVisible()
    const first = screen.getByRole('textbox', { name: 'Digit 1 of 6' })
    expect(first).toHaveFocus()
    expect(first).toHaveAttribute('autocomplete', 'one-time-code')
    expect(first).toHaveAttribute('inputmode', 'numeric')
    expect(await axePage(container)).toHaveNoViolations()
    expect(callTo(api, '/api/auth/sign-in').body).toEqual({
      email: 'maya@example.org',
      next: '/teams/7',
    })
    expect(callTo(api, '/api/auth/sign-in').headers.get('X-CSRF-Token')).toBe(CSRF)

    // The sixth digit signs in by itself: no button press needed.
    await userEvent.keyboard('123 456')
    expect(await screen.findByRole('heading', { name: 'Team page' })).toBeVisible()
    expect(router.state.location.pathname).toBe('/teams/7')
    expect(callTo(api, '/api/auth/sign-in/code').body).toEqual({
      email: 'maya@example.org',
      code: '123456',
    })
    expect(callTo(api, '/api/auth/sign-in/code').count).toBe(1)
  })

  it('pasting the whole code fills every box and signs in', async () => {
    const api = stubApi(signedOut, {
      'POST /api/auth/sign-in': () => ({ status: 202, body: { status: 'check_email' } }),
      'POST /api/auth/sign-in/code': signInOk,
    })
    renderAt('/sign-in')
    await userEvent.type(
      await screen.findByRole('textbox', { name: 'Email address' }),
      'maya@example.org{Enter}',
    )
    await screen.findByRole('heading', { name: 'Check your email' })
    await userEvent.paste('654-321')
    expect(await screen.findByRole('heading', { name: 'Home page' })).toBeVisible()
    expect(callTo(api, '/api/auth/sign-in/code').body).toEqual({
      email: 'maya@example.org',
      code: '654321',
    })
  })

  it('explains a wrong code next to the field and keeps what was typed', async () => {
    stubApi(signedOut, {
      'POST /api/auth/sign-in': () => ({ status: 202, body: { status: 'check_email' } }),
      'POST /api/auth/sign-in/code': () => problem(400, 'invalid_code'),
    })
    const { container } = renderAt('/sign-in')
    await userEvent.type(
      await screen.findByRole('textbox', { name: 'Email address' }),
      'maya@example.org{Enter}',
    )
    await screen.findByRole('heading', { name: 'Check your email' })
    await userEvent.keyboard('000000')
    expect(await screen.findByText(/That code didn't work/)).toBeVisible()
    const boxes = screen.getAllByRole('textbox', { name: /^Digit \d of 6$/ })
    for (const box of boxes) {
      expect(box).toHaveAttribute('aria-invalid', 'true')
      expect(box).toHaveValue('0')
    }
    expect(boxes[0]).toHaveFocus()
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('checks the email and the code before asking the API', async () => {
    const api = stubApi(signedOut, {
      'POST /api/auth/sign-in': () => ({ status: 202, body: { status: 'check_email' } }),
    })
    renderAt('/sign-in')
    await userEvent.click(await screen.findByRole('button', { name: 'Email me a code' }))
    expect(screen.getByText(/like maya@example.org/)).toBeVisible()
    expect(callTo(api, '/api/auth/sign-in').count).toBe(0)

    await userEvent.type(screen.getByRole('textbox', { name: /Email address/ }), 'm@x.org{Enter}')
    await screen.findByRole('heading', { name: 'Check your email' })
    await userEvent.keyboard('12{Enter}')
    expect(screen.getByText('Enter the 6 digits from the email.')).toBeVisible()
    expect(callTo(api, '/api/auth/sign-in/code').count).toBe(0)
  })

  it('the code boxes are one Tab stop: Tab leaves them even when they are empty', async () => {
    stubApi(signedOut, {
      'POST /api/auth/sign-in': () => ({ status: 202, body: { status: 'check_email' } }),
    })
    renderAt('/sign-in')
    await userEvent.type(
      await screen.findByRole('textbox', { name: 'Email address' }),
      'maya@example.org{Enter}',
    )
    const first = await screen.findByRole('textbox', { name: 'Digit 1 of 6' })
    expect(first).toHaveFocus()
    await userEvent.tab()
    expect(screen.getByRole('button', { name: 'Sign in' })).toHaveFocus()
    await userEvent.tab({ shift: true })
    expect(first).toHaveFocus()
    // Arrow keys move inside; after two digits the third box is the Tab stop.
    await userEvent.keyboard('12')
    expect(screen.getByRole('textbox', { name: 'Digit 3 of 6' })).toHaveFocus()
    expect(screen.getByRole('textbox', { name: 'Digit 3 of 6' })).toHaveAttribute('tabindex', '0')
    expect(first).toHaveAttribute('tabindex', '-1')
  })

  it('sends a new email, or goes back to change the address', async () => {
    const api = stubApi(signedOut, {
      'POST /api/auth/sign-in': () => ({ status: 202, body: { status: 'check_email' } }),
    })
    renderAt('/sign-in')
    await userEvent.type(
      await screen.findByRole('textbox', { name: 'Email address' }),
      'maya@example.org{Enter}',
    )
    await userEvent.click(await screen.findByRole('button', { name: 'Send a new email' }))
    expect(await screen.findByText('We sent a new email.')).toBeVisible()
    expect(callTo(api, '/api/auth/sign-in').count).toBe(2)
    await userEvent.click(screen.getByRole('button', { name: 'Use a different email' }))
    expect(screen.getByRole('heading', { name: 'Sign in to PathCreators' })).toBeVisible()
  })

  it('says when this network has tried too often', async () => {
    stubApi(signedOut, { 'POST /api/auth/sign-in': () => problem(429, 'rate_limited') })
    renderAt('/sign-in')
    await userEvent.type(
      await screen.findByRole('textbox', { name: 'Email address' }),
      'maya@example.org{Enter}',
    )
    expect(await screen.findByText(/Too many tries from this network/)).toBeVisible()
  })

  it('confirms a sign-out', async () => {
    stubApi(signedOut)
    renderAt('/sign-in', { signedOut: true })
    expect(await screen.findByText("You've signed out.")).toBeVisible()
  })

  it('shows the developer sign-in only when the API offers it', async () => {
    stubApi(signedOut)
    const first = renderAt('/sign-in')
    await screen.findByRole('heading', { name: 'Sign in to PathCreators' })
    expect(screen.queryByText('Developer sign-in')).not.toBeInTheDocument()
    first.unmount()

    const api = stubApi({ ...signedOut, dev_login: true }, { 'POST /api/auth/dev-login': signInOk })
    const { container } = renderAt('/sign-in')
    expect(await screen.findByText('Developer sign-in')).toBeVisible()
    expect(await axePage(container)).toHaveNoViolations()
    await userEvent.click(screen.getByRole('button', { name: 'Sign in without email' }))
    expect(await screen.findByRole('heading', { name: 'Home page' })).toBeVisible()
    expect(callTo(api, '/api/auth/dev-login').body).toEqual({ email: 'dev@example.org' })
  })

  it('links quietly to how PathCreators was built', async () => {
    stubApi(signedOut)
    const { container, router } = renderAt('/sign-in')
    const link = await screen.findByRole('link', { name: 'How PathCreators was built' })
    expect(link).toHaveAttribute('href', '/how-this-was-built')
    expect(await axePage(container)).toHaveNoViolations()
    // From the keyboard: once focused, Enter follows it.
    const user = userEvent.setup()
    link.focus()
    expect(link).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(router.state.location.pathname).toBe('/how-this-was-built')
  })

  it('sits in the auth layout: the brand panel and a way back to the landing page', async () => {
    stubApi(signedOut)
    const { router } = renderAt('/sign-in')
    await screen.findByRole('heading', { name: 'Sign in to PathCreators' })
    const panel = screen.getByRole('complementary', { name: 'About PathCreators' })
    expect(panel).toHaveTextContent('Build together at FaithTech events.')
    expect(within(panel).getAllByRole('listitem')).toHaveLength(3)
    // One link for phones (the wordmark), one for desktop ("‹ PathCreators home").
    const home = screen.getAllByRole('link', { name: 'PathCreators home' })
    expect(home).toHaveLength(2)
    for (const link of home) expect(link).toHaveAttribute('href', '/')
    await userEvent.click(home[1] as HTMLElement)
    expect(router.state.location.pathname).toBe('/')
  })

  it('tells signed-in people they are already signed in', async () => {
    stubApi(signedIn())
    renderAt('/sign-in')
    expect(await screen.findByRole('heading', { name: "You're signed in" })).toBeVisible()
  })
})

describe('in the real app shell (`handle.shell: none`)', () => {
  it('draws no app frame: the auth layout brings skip link and main; announcer and toasts stay', async () => {
    stubApi(signedOut)
    const router = createMemoryRouter(
      [
        {
          path: '/',
          element: <AppLayout items={[]} />,
          children: [...applyRouteGuards(routes, []), { path: 'teams', element: <h1>Teams</h1> }],
        },
      ],
      { initialEntries: ['/sign-in'] },
    )
    const { container } = render(<RouterProvider router={router} />)
    await screen.findByRole('heading', { name: 'Sign in to PathCreators', level: 1 })
    // One main, the layout's own, with the id the skip link and the route announcer use.
    const mains = screen.getAllByRole('main')
    expect(mains).toHaveLength(1)
    expect(mains[0]).toHaveAttribute('id', 'main-content')
    expect(screen.getByRole('link', { name: 'Skip to main content' })).toHaveAttribute(
      'href',
      '#main-content',
    )
    // No app chrome: no sidebar, no top bar, no public header's Sign in button.
    expect(screen.queryByRole('navigation')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Open menu' })).toBeNull()
    expect(screen.queryByRole('link', { name: 'Sign in' })).toBeNull()
    // Still mounted by the shell: the route announcer and the toast region.
    expect(screen.getByTestId('route-announcer')).toHaveAttribute('aria-live', 'polite')
    toast.success('Hello')
    expect(await screen.findByText('Hello')).toBeVisible()
    await waitFor(() => {
      expect(document.title).toBe('Sign in to PathCreators') // read from main's h1
    })
    expect(await axePage(container)).toHaveNoViolations()
  })
})

describe('link confirm page', () => {
  it('signs in only after the button press, and wipes the token from the address bar', async () => {
    window.history.replaceState(null, '', '/sign-in/link#token=abcdefghijklmnopqrstuvwxyz012345')
    const api = stubApi(signedOut, {
      'POST /api/auth/sign-in/link/preview': () => ({ body: { email_hint: 'm***@example.org' } }),
      'POST /api/auth/sign-in/link': () => ({ body: { ...signedIn(), next: '/teams/7' } }),
    })
    const { container } = renderAt('/sign-in/link')
    const button = await screen.findByRole('button', { name: 'Sign in' })
    // Before the button: which address the link signs in as, masked.
    expect(screen.getByTestId('link-email')).toHaveTextContent('m***@example.org')
    expect(callTo(api, '/api/auth/sign-in/link/preview').body).toEqual({
      token: 'abcdefghijklmnopqrstuvwxyz012345',
    })
    expect(window.location.hash).toBe('')
    expect(callTo(api, '/api/auth/sign-in/link').count).toBe(0) // opening is not signing in
    expect(document.head.querySelector('meta[name="referrer"]')).toHaveAttribute(
      'content',
      'no-referrer',
    )
    expect(await axePage(container)).toHaveNoViolations()

    await userEvent.click(button)
    expect(await screen.findByRole('heading', { name: 'Team page' })).toBeVisible()
    expect(callTo(api, '/api/auth/sign-in/link').body).toEqual({
      token: 'abcdefghijklmnopqrstuvwxyz012345',
    })
  })

  it('explains an expired or used link and offers a new email', async () => {
    window.history.replaceState(null, '', '/sign-in/link#token=abcdefghijklmnopqrstuvwxyz012345')
    stubApi(signedOut, {
      'POST /api/auth/sign-in/link/preview': () => ({ body: { email_hint: 'm***@example.org' } }),
      'POST /api/auth/sign-in/link': () => problem(400, 'invalid_link'),
    })
    const { container } = renderAt('/sign-in/link')
    await userEvent.click(await screen.findByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'This sign-in link has expired or was already used.',
    )
    expect(screen.getByRole('link', { name: 'Ask for a new sign-in email' })).toHaveAttribute(
      'href',
      '/sign-in',
    )
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('explains a used link before offering the button', async () => {
    window.history.replaceState(null, '', '/sign-in/link#token=abcdefghijklmnopqrstuvwxyz012345')
    stubApi(signedOut, {
      'POST /api/auth/sign-in/link/preview': () => problem(400, 'invalid_link'),
    })
    renderAt('/sign-in/link')
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'This sign-in link has expired or was already used.',
    )
    expect(screen.queryByRole('button', { name: 'Sign in' })).not.toBeInTheDocument()
  })

  it('warns that it will switch accounts when someone else is signed in', async () => {
    window.history.replaceState(null, '', '/sign-in/link#token=abcdefghijklmnopqrstuvwxyz012345')
    stubApi(signedIn(), {
      'POST /api/auth/sign-in/link/preview': () => ({ body: { email_hint: 'm***@example.org' } }),
      'POST /api/auth/sign-in/link': () => ({
        body: {
          ...signedIn({ display_name: 'Mallory' }),
          next: null,
          switched_from: 'Maya Cohen',
        },
      }),
    })
    const { router, container } = renderAt('/sign-in/link')
    expect(await screen.findByText(/You're signed in as/)).toHaveTextContent(
      "You're signed in as Maya Cohen now. Signing in switches this browser",
    )
    expect(await axePage(container)).toHaveNoViolations()
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    await screen.findByRole('heading', { name: 'Home page' })
    expect(router.state.location.state).toEqual({
      accountSwitch: { from: 'Maya Cohen', to: 'Mallory' },
    })
  })

  it('explains a link that lost its token', async () => {
    stubApi(signedOut)
    renderAt('/sign-in/link')
    expect(await screen.findByRole('alert')).toHaveTextContent('This sign-in link is incomplete.')
  })
})

describe('account page', () => {
  it('shows your role on your team, as the sidebar does (#20)', async () => {
    stubApi(signedIn({ roles: ['participant'] }), leaderHome(homeTeam({ my_role: 'member' })))
    renderAt('/account')
    const roles = await screen.findByRole('list', { name: 'Your roles' })
    expect(await within(roles).findByText('Builder on Lamplight')).toBeVisible()
    expect(roles).toHaveTextContent('Participant')
  })

  it('needs sign-in', async () => {
    stubApi(signedOut)
    renderAt('/account')
    expect(await screen.findByRole('heading', { name: 'Sign in to PathCreators' })).toBeVisible()
  })

  it('shows your name, email and roles, and saves a new name only once it changed', async () => {
    const api = stubApi(signedIn({ roles: ['event-manager', 'participant'] }), {
      'PATCH /api/auth/me': () => ({ body: { ...signedIn().user, display_name: 'Maya C.' } }),
    })
    const { container } = renderAt('/account')
    expect(await screen.findByRole('heading', { name: 'Your account', level: 1 })).toBeVisible()
    expect(screen.getByTestId('account-name')).toHaveTextContent('Maya Cohen')
    expect(screen.getAllByText('maya@example.org')[0]).toBeVisible()
    expect(screen.getByRole('list', { name: 'Your roles' })).toHaveTextContent(
      'Event managerParticipant',
    )
    for (const name of [
      'Profile',
      'Sign-in and security',
      'Your devices',
      'Your data',
      'Danger zone',
    ]) {
      expect(screen.getByRole('region', { name })).toBeVisible()
    }
    expect(await axePage(container)).toHaveNoViolations()

    const save = screen.getByRole('button', { name: 'Save name' })
    expect(save).toBeDisabled() // nothing to save yet
    const name = screen.getByRole('textbox', { name: /Your name/ })
    await userEvent.clear(name)
    await userEvent.type(name, 'Maya C.')
    expect(save).toBeEnabled()
    await userEvent.click(save)
    await waitFor(() => {
      expect(save).toBeDisabled()
    })
    expect(name).toHaveFocus()
    expect(callTo(api, '/api/auth/me').body).toEqual({ display_name: 'Maya C.' })
    expect(callTo(api, '/api/auth/me').headers.get('X-CSRF-Token')).toBe(CSRF)
  })

  it('says why an empty name is refused, on the field', async () => {
    const api = stubApi(signedIn())
    renderAt('/account')
    const name = await screen.findByRole('textbox', { name: /Your name/ })
    await userEvent.clear(name)
    await userEvent.click(screen.getByRole('button', { name: 'Save name' }))
    expect(name).toHaveAccessibleDescription(/Add your name/)
    expect(callTo(api, '/api/auth/me').count).toBe(0)
  })
})

describe('signing in', () => {
  it.each([
    ['code', '/api/auth/sign-in/code', (c: QueryClient) => signInWithCode(c, 'b@example.org', '1')],
    ['link', '/api/auth/sign-in/link', (c: QueryClient) => signInWithLink(c, 'token')],
  ])('with a %s drops everything cached for the previous account', async (_, path, signIn) => {
    stubApi(signedIn(), { [`POST ${path}`]: () => ({ body: signedIn({ id: 'b' }) }) })
    const client = new QueryClient()
    client.setQueryData(['intake', 'team-1', 'members'], { needs: 'private' })
    await signIn(client)
    expect(client.getQueryData(['intake', 'team-1', 'members'])).toBeUndefined()
    expect(client.getQueryData(['auth', 'session'])).toEqual(signedIn({ id: 'b' }))
  })
})
