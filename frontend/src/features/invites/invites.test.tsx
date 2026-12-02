import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import {
  callTo,
  CSRF,
  problem,
  signedIn,
  signedOut,
  stubApi,
  type Reply,
} from '../../app/auth/testing'
import { toast } from '../../components/ui/toast'
import { axePage } from '../../test/axe'
import { routes as authRoutes } from '../auth/routes'
import { forgetTakenToken, passwordProblem, type InvitePreview } from './api'
import { routes } from './routes'

const TOKEN = 'abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG'
const GOOD = 'lamp river orange kite'
const RULES = 'At least 12 characters. A few words you’ll remember work well.'

function preview(overrides: Partial<InvitePreview> = {}): InvitePreview {
  return {
    purpose: 'setup',
    email: null,
    role: 'participant',
    role_label: 'Participant',
    event_name: null,
    expires_at: '2030-03-10T18:00:00Z',
    password_rules: RULES,
    password_min_length: 12,
    password_max_length: 128,
    ...overrides,
  }
}

beforeEach(() => {
  forgetTakenToken()
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  window.history.replaceState(null, '', '/')
})

function renderInvite(hash = `#token=${TOKEN}`) {
  // The page reads the token from the real address bar, like a browser opening the link.
  window.history.replaceState(null, '', `/invite${hash}`)
  const router = createMemoryRouter(
    [...routes, ...authRoutes, { index: true, element: <h1>Home page</h1> }],
    { initialEntries: ['/invite'] },
  )
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <div>
        <RouterProvider router={router} />
      </div>
    </QueryClientProvider>,
  )
  return { router, ...view }
}

const signedInReply = (): Reply => ({ body: { ...signedIn(), next: null } })

describe('the password rules the browser checks', () => {
  const rules = { min: 12, max: 128 }
  it('asks for length, not composition', () => {
    expect(passwordProblem('short', null, rules)).toMatch(/at least 12/)
    expect(passwordProblem(GOOD, null, rules)).toBeNull()
    expect(passwordProblem('x'.repeat(129), null, rules)).toMatch(/128 characters or fewer/)
    expect(passwordProblem('', null, rules)).toBe('Choose a password.')
  })
  it('refuses the email address and counts characters like the API', () => {
    expect(passwordProblem('Maya.Cohen@Example.org', 'maya.cohen@example.org', rules)).toMatch(
      /email address/,
    )
    expect(passwordProblem('😀'.repeat(11), null, rules)).toMatch(/at least 12/)
  })
})

describe('invite page', () => {
  it('sets up an account and lands signed in on the home page', async () => {
    const toasted = vi.spyOn(toast, 'success')
    const api = stubApi(signedOut, {
      'POST /api/auth/invite/preview': () => ({ body: preview({ event_name: 'Build Night' }) }),
      'POST /api/auth/invite/accept': signedInReply,
    })
    const { router, container } = renderInvite()
    await screen.findByRole('textbox', { name: 'Your name' })
    expect(screen.getByRole('heading', { name: 'Set up your account' })).toBeVisible()
    expect(window.location.hash).toBe('') // the token left the address bar at once
    expect(screen.getByTestId('invite-context')).toHaveTextContent(
      "You're joining Build Night as a participant.",
    )
    expect(await axePage(container)).toHaveNoViolations()

    await userEvent.type(screen.getByRole('textbox', { name: 'Your name' }), 'Maya Cohen')
    await userEvent.type(screen.getByRole('textbox', { name: 'Email address' }), 'maya@example.org')
    const password = screen.getByLabelText('Password')
    expect(password).toHaveAttribute('type', 'password')
    expect(password).toHaveAttribute('autocomplete', 'new-password')
    // The policy (its length part is said by the strength meter) and the meter itself.
    expect(password).toHaveAccessibleDescription(
      'A few words you’ll remember work well. Use at least 12 characters.',
    )
    // One password field: no "type it again", the eye shows what was typed instead.
    expect(screen.queryByLabelText('Type the password again')).toBeNull()
    await userEvent.type(password, GOOD)
    expect(password).toHaveAccessibleDescription(/Strong\.$/)
    const eye = screen.getByRole('button', { name: 'Show password' })
    expect(eye).toHaveAttribute('aria-pressed', 'false')
    await userEvent.click(eye)
    expect(eye).toHaveAttribute('aria-pressed', 'true')
    expect(password).toHaveAttribute('type', 'text')
    await userEvent.click(screen.getByRole('button', { name: 'Set up my account' }))

    expect(await screen.findByRole('heading', { name: 'Home page' })).toBeVisible()
    expect(router.state.location.pathname).toBe('/')
    // A participant invite puts you on no team: home welcomes you with what to do next (#19).
    expect(router.state.location.state).toMatchObject({ welcome: { event: 'Build Night' } })
    expect(toasted).toHaveBeenCalledWith('Your account is ready', {
      description: 'Welcome to PathCreators, Maya Cohen.',
    })
    const sent = callTo(api, '/api/auth/invite/accept')
    expect(sent.body).toEqual({
      token: TOKEN,
      name: 'Maya Cohen',
      email: 'maya@example.org',
      password: GOOD,
    })
    expect(sent.headers.get('X-CSRF-Token')).toBe(CSRF)
    expect(callTo(api, '/api/auth/invite/preview').body).toEqual({ token: TOKEN })
  })

  it('says what is wrong next to each field, live after the first try', async () => {
    const api = stubApi(signedOut, {
      'POST /api/auth/invite/preview': () => ({ body: preview() }),
    })
    const { container } = renderInvite()
    await screen.findByRole('textbox', { name: 'Your name' })
    await userEvent.type(screen.getByLabelText('Password'), 'too short')
    await userEvent.click(screen.getByRole('button', { name: 'Set up my account' }))

    const name = screen.getByRole('textbox', { name: 'Your name' })
    expect(name).toHaveFocus()
    expect(name).toHaveAttribute('aria-invalid', 'true')
    expect(name).toHaveAccessibleDescription(/Add your name/)
    expect(screen.getByLabelText('Password')).toHaveAccessibleDescription(/at least 12/)
    // Several problems: a summary linking to each field, without taking focus from the first.
    const summary = screen.getByRole('group', { name: 'Fix these to continue' })
    expect(summary).toHaveTextContent(/Add your name/)
    expect(summary).toHaveTextContent(/Enter your email address/)
    expect(await axePage(container)).toHaveNoViolations()

    await userEvent.type(name, 'Maya')
    expect(name).not.toHaveAttribute('aria-invalid')
    await userEvent.type(screen.getByLabelText('Password'), ' and longer')
    expect(screen.getByLabelText('Password')).not.toHaveAttribute('aria-invalid')
    expect(callTo(api, '/api/auth/invite/accept').count).toBe(0)
  })

  it('locks the address when the link names one', async () => {
    stubApi(signedOut, {
      'POST /api/auth/invite/preview': () => ({
        body: preview({
          email: 'sam@example.org',
          role: 'event-manager',
          role_label: 'Event manager',
        }),
      }),
    })
    renderInvite()
    const email = await screen.findByRole('textbox', { name: 'Email address' })
    expect(email).toHaveValue('sam@example.org')
    expect(email).toHaveAttribute('readonly')
    expect(email).toHaveAccessibleDescription('This link is for this address only.')
    expect(screen.getByTestId('invite-context')).toHaveTextContent(
      "You're joining as an event manager for every event.",
    )
  })

  it('shows the server’s answer on the field: an existing account can sign in instead', async () => {
    stubApi(signedOut, {
      'POST /api/auth/invite/preview': () => ({ body: preview() }),
      'POST /api/auth/invite/accept': () => ({
        status: 409,
        body: {
          detail: {
            code: 'account_exists',
            message: 'There is an account.',
            fields: { email: 'There is an account.' },
          },
        },
      }),
    })
    renderInvite()
    await screen.findByRole('textbox', { name: 'Your name' })
    await userEvent.type(screen.getByRole('textbox', { name: 'Your name' }), 'Maya')
    await userEvent.type(screen.getByRole('textbox', { name: 'Email address' }), 'maya@example.org')
    await userEvent.type(screen.getByLabelText('Password'), GOOD)
    await userEvent.click(screen.getByRole('button', { name: 'Set up my account' }))
    const email = screen.getByRole('textbox', { name: 'Email address' })
    await waitFor(() => {
      expect(email).toHaveFocus()
    })
    expect(email).toHaveAccessibleDescription(/already an account/)
    expect(screen.getByRole('link', { name: 'Sign in instead' })).toHaveAttribute(
      'href',
      '/sign-in',
    )
  })

  it('choose a new password from a reset link', async () => {
    const api = stubApi(signedOut, {
      'POST /api/auth/invite/preview': () => ({
        body: preview({
          purpose: 'reset',
          email: 'maya@example.org',
          role: null,
          role_label: null,
        }),
      }),
      'POST /api/auth/invite/accept': signedInReply,
    })
    const { container } = renderInvite()
    await screen.findByLabelText('New password')
    expect(screen.getByRole('heading', { name: 'Choose a new password' })).toBeVisible()
    expect(screen.queryByRole('textbox', { name: 'Your name' })).toBeNull()
    expect(screen.getByRole('textbox', { name: 'Email address' })).toHaveAttribute(
      'autocomplete',
      'username',
    )
    expect(await axePage(container)).toHaveNoViolations()
    expect(screen.getByTestId('invite-context')).toHaveTextContent(/For maya@example.org/)
    await userEvent.type(screen.getByLabelText('New password'), GOOD)
    await userEvent.click(screen.getByRole('button', { name: 'Save and sign in' }))
    expect(await screen.findByRole('heading', { name: 'Home page' })).toBeVisible()
    expect(callTo(api, '/api/auth/invite/accept').body).toEqual({
      token: TOKEN,
      name: null,
      email: null,
      password: GOOD,
    })
  })

  it('a used or expired link gets a friendly page', async () => {
    stubApi(signedOut, {
      'POST /api/auth/invite/preview': () => problem(404, 'invalid_invite'),
    })
    const { container } = renderInvite()
    expect(await screen.findByRole('heading', { name: "This link doesn't work" })).toBeVisible()
    expect(screen.getByText(/Ask the person who sent it/)).toBeVisible()
    expect(screen.getByRole('link', { name: 'Sign in' })).toHaveAttribute('href', '/sign-in')
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('says when the link could not be checked, and tries again', async () => {
    let fail = true
    stubApi(signedOut, {
      'POST /api/auth/invite/preview': () =>
        fail ? problem(503, 'try_again_shortly') : { body: preview() },
    })
    renderInvite()
    expect(
      await screen.findByRole('heading', { name: "We couldn't check your link" }),
    ).toBeVisible()
    expect(screen.getByRole('alert')).toHaveTextContent(/busy right now/)
    fail = false
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('textbox', { name: 'Your name' })).toBeVisible()
  })

  it('a link with no token says to copy the whole link', async () => {
    const api = stubApi(signedOut)
    renderInvite('')
    expect(await screen.findByRole('heading', { name: "This link doesn't work" })).toBeVisible()
    expect(screen.getByText(/Copy the whole link/)).toBeVisible()
    expect(callTo(api, '/api/auth/invite/preview').count).toBe(0)
  })
})

describe('sign-in page: password tab', () => {
  function renderSignIn() {
    const router = createMemoryRouter(
      [...authRoutes, { index: true, element: <h1>Home page</h1> }],
      { initialEntries: ['/sign-in'] },
    )
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const view = render(
      <QueryClientProvider client={client}>
        <div>
          <RouterProvider router={router} />
        </div>
      </QueryClientProvider>,
    )
    return { router, ...view }
  }

  afterEach(() => {
    localStorage.clear()
  })

  it('signs in with email and password, beside the email link', async () => {
    const api = stubApi(signedOut, {
      'POST /api/auth/sign-in/password': signedInReply,
    })
    const { container } = renderSignIn()
    const tabs = await screen.findByRole('tablist', { name: 'How to sign in' })
    expect(tabs).toBeVisible()
    expect(screen.getByRole('tab', { name: 'Email me a link or code' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    // Arrow keys move between the tabs (WAI-ARIA tabs).
    screen.getByRole('tab', { name: 'Email me a link or code' }).focus()
    await userEvent.keyboard('{ArrowRight}')
    expect(screen.getByRole('tab', { name: 'Password' })).toHaveAttribute('aria-selected', 'true')
    expect(await axePage(container)).toHaveNoViolations()

    await userEvent.type(screen.getByRole('textbox', { name: 'Email address' }), 'maya@example.org')
    await userEvent.type(screen.getByLabelText('Password', { selector: 'input' }), GOOD)
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('heading', { name: 'Home page' })).toBeVisible()
    expect(callTo(api, '/api/auth/sign-in/password').body).toEqual({
      email: 'maya@example.org',
      password: GOOD,
      next: null,
    })
    expect(localStorage.getItem('pathcreators-sign-in-method')).toBe('password')
  })

  it('"Forgot password?" explains the reset link, and switches to the email code', async () => {
    stubApi(signedOut)
    const { container } = renderSignIn()
    await userEvent.click(await screen.findByRole('tab', { name: 'Password' }))
    await userEvent.click(screen.getByRole('button', { name: 'Forgot password?' }))
    const sheet = await screen.findByRole('dialog', { name: 'Forgot your password?' })
    expect(sheet).toHaveTextContent(/ask .*for a password reset link/i)
    expect(await axePage(container)).toHaveNoViolations()
    await userEvent.click(screen.getByRole('button', { name: 'Email me a code instead' }))
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull()
    })
    expect(screen.getByRole('tab', { name: 'Email me a link or code' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    await waitFor(() => {
      expect(screen.getByRole('textbox', { name: 'Email address' })).toHaveFocus()
    })
    expect(localStorage.getItem('pathcreators-sign-in-method')).toBe('email')
  })

  it('opens on the tab chosen last time', async () => {
    localStorage.setItem('pathcreators-sign-in-method', 'password')
    stubApi(signedOut)
    renderSignIn()
    expect(await screen.findByRole('tab', { name: 'Password' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
  })

  it('one plain message for a wrong email or password, on the password field', async () => {
    stubApi(signedOut, {
      'POST /api/auth/sign-in/password': () => problem(400, 'invalid_credentials'),
    })
    renderSignIn()
    await userEvent.click(await screen.findByRole('tab', { name: 'Password' }))
    await userEvent.type(screen.getByRole('textbox', { name: 'Email address' }), 'maya@example.org')
    await userEvent.type(screen.getByLabelText('Password', { selector: 'input' }), 'not it at all')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    const password = screen.getByLabelText('Password', { selector: 'input' })
    await waitFor(() => {
      expect(password).toHaveAttribute('aria-invalid', 'true')
    })
    expect(password).toHaveFocus()
    expect(screen.getByRole('alert')).toHaveTextContent(/email and password don't match/)
  })
})

describe('account page after a reclaim', () => {
  it('says the invite’s password was removed', async () => {
    stubApi(signedIn())
    const router = createMemoryRouter(authRoutes, {
      initialEntries: [{ pathname: '/account', state: { passwordRemoved: true } }],
    })
    render(
      <QueryClientProvider client={new QueryClient()}>
        <div>
          <RouterProvider router={router} />
        </div>
      </QueryClientProvider>,
    )
    expect(await screen.findByTestId('password-removed')).toHaveTextContent(
      /password set through the invite link was removed/,
    )
  })
})
