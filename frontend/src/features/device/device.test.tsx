import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { callTo, signedIn, signedOut, stubApi, type Reply } from '../../app/auth/testing'
import type { SessionState } from '../../app/auth/session'
import { axePage } from '../../test/axe'
import { normaliseCode, rememberCode, takeRememberedCode, type DeviceRequest } from './api'
import { formatWindow } from './format'
import { guessOs } from './os'
import { routes } from './routes'

const TEAM = {
  team_id: 'team-1',
  team_name: 'Lamplight',
  event_id: 'ev-1',
  event_name: 'Build Night Beirut',
  window_opens_at: '2030-03-10T16:00:00Z',
  window_closes_at: '2030-03-10T21:30:00Z',
  access_ends_at: '2030-03-10T22:30:00Z',
  hard_expires_at: '2030-03-11T22:00:00Z',
}

function makeRequest(overrides: Partial<DeviceRequest> = {}): DeviceRequest {
  return {
    user_code: 'WDJB-MJHT',
    client_name: 'Creator 0.1.0 on macOS (arm64)',
    device_name: 'dans-macbook',
    requested_at: new Date().toISOString(),
    expires_at: new Date(Date.now() + 600_000).toISOString(),
    same_network: true,
    teams: [TEAM],
    blocked: [],
    ...overrides,
  }
}

beforeEach(() => {
  sessionStorage.clear()
  window.history.replaceState(null, '', '/')
})
afterEach(() => {
  vi.unstubAllGlobals()
})

function renderAt(
  session: SessionState,
  api: Record<string, (init?: RequestInit) => Reply> = {},
  hash = '',
) {
  // The page reads the code from the real location's fragment, as a browser would.
  window.history.replaceState(null, '', `/device${hash}`)
  const mock = stubApi(session, api)
  const router = createMemoryRouter(
    [...routes, { path: 'sign-in', element: <h1>Sign in page</h1> }],
    { initialEntries: ['/device'] },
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

describe('device approval page', () => {
  it('looks up the code from the link, shows who asks, and approves only after the tick', async () => {
    const user = userEvent.setup()
    const { mock, container } = renderAt(
      signedIn({ id: 'user-2' }),
      {
        'POST /api/creator/device/lookup': () => ({ body: makeRequest() }),
        'POST /api/creator/device/approve': () => ({
          body: { status: 'approved', team_name: 'Lamplight', event_name: 'Build Night Beirut' },
        }),
      },
      '#code=wdjb-mjht',
    )
    expect(
      await screen.findByRole('heading', { name: 'Connect this computer to your team?' }),
    ).toBeVisible()
    expect(window.location.hash).toBe('') // taken out of the address bar
    expect(callTo(mock, '/api/creator/device/lookup').body).toEqual({ user_code: 'WDJB-MJHT' })
    expect(screen.getByText('WDJB-MJHT')).toBeVisible()
    expect(screen.getByText('Creator 0.1.0 on macOS (arm64)')).toBeVisible()
    expect(screen.getByText(/dans-macbook/)).toBeVisible()
    expect(screen.getByText('(reported by the computer)')).toBeVisible()
    expect(screen.getByText(/started from the network you're on now/)).toBeVisible()
    expect(screen.getByText('Lamplight')).toBeVisible()
    expect((await axePage(container)).violations).toEqual([])

    const approve = screen.getByRole('button', { name: 'Approve' })
    expect(approve).toBeDisabled()
    expect(approve).toHaveAccessibleDescription('Tick the box above to approve.')
    await user.click(
      screen.getByRole('checkbox', { name: 'I started this sign-in myself, on my own computer' }),
    )
    expect(approve).toBeEnabled()
    await user.click(approve)
    expect(await screen.findByRole('heading', { name: "You're connected" })).toBeVisible()
    // The way on: back to the terminal (a command to check), or the team page.
    expect(screen.getByText(/go back to your terminal/)).toBeVisible()
    expect(screen.getByRole('textbox', { name: 'Command to check the sign-in' })).toHaveValue(
      'creator whoami',
    )
    expect(screen.getByRole('link', { name: 'Go to your team page' })).toHaveAttribute(
      'href',
      '/teams/team-1',
    )
    expect((await axePage(container)).violations).toEqual([])
    const sent = callTo(mock, '/api/creator/device/approve')
    expect(sent.body).toEqual({ user_code: 'WDJB-MJHT', team_id: 'team-1' })
    expect(sent.headers.get('X-CSRF-Token')).toBe('csrf-test-token')
  })

  it('warns when the request came from another network, and can deny', async () => {
    const user = userEvent.setup()
    const { mock } = renderAt(
      signedIn(),
      {
        'POST /api/creator/device/lookup': () => ({ body: makeRequest({ same_network: false }) }),
        'POST /api/creator/device/deny': () => ({ body: { status: 'denied' } }),
      },
      '#code=WDJB-MJHT',
    )
    expect(
      await screen.findByText('This sign-in was started on a different network from this browser.'),
    ).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Deny' }))
    expect(await screen.findByRole('heading', { name: 'Sign-in denied' })).toBeVisible()
    expect(screen.getByRole('textbox', { name: 'Command to sign in again' })).toHaveValue(
      'creator login',
    )
    expect(callTo(mock, '/api/creator/device/deny').body).toEqual({ user_code: 'WDJB-MJHT' })
  })

  it('tells people who are not builders on an approved team why they cannot approve', async () => {
    const { container } = renderAt(
      signedIn(),
      {
        'POST /api/creator/device/lookup': () => ({
          body: makeRequest({
            teams: [],
            blocked: [
              {
                team_id: 't1',
                team_name: 'Lamplight',
                event_name: 'Build Night',
                reason: 'team_pending',
              },
              { team_id: 't2', team_name: 'Orbit', event_name: 'Old Night', reason: 'not_builder' },
              {
                team_id: 't3',
                team_name: 'Beacon',
                event_name: 'Spring Night',
                reason: 'suspended',
              },
            ],
          }),
        }),
      },
      '#code=WDJB-MJHT',
    )
    expect(
      await screen.findByText('Only builders on an approved team can connect Creator.'),
    ).toBeVisible()
    expect(screen.getByText(/Lamplight \(Build Night\) isn't approved yet/)).toBeVisible()
    expect(screen.getByText(/You're not marked as a builder on Orbit/)).toBeVisible()
    expect(screen.getByText(/paused AI access for you on Beacon \(Spring Night\)/)).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Deny this sign-in' })).toBeVisible()
    // Not a dead end: the teams, and each team page where leaders mark builders.
    expect(
      screen.getByRole('heading', { name: "This computer can't connect yet", level: 1 }),
    ).toBeVisible()
    expect(screen.getByRole('link', { name: 'Go to your teams' })).toHaveAttribute('href', '/teams')
    expect(screen.getByRole('link', { name: "Open Orbit's team page" })).toHaveAttribute(
      'href',
      '/teams/t2',
    )
    expect(screen.getByRole('button', { name: 'Use another code' })).toBeVisible()
    expect((await axePage(container)).violations).toEqual([])
  })

  it('asks which team when there are several', async () => {
    const user = userEvent.setup()
    const other = { ...TEAM, team_id: 'team-2', team_name: 'Orbit', event_name: 'Spring Night' }
    const { mock } = renderAt(
      signedIn(),
      {
        'POST /api/creator/device/lookup': () => ({ body: makeRequest({ teams: [TEAM, other] }) }),
        'POST /api/creator/device/approve': () => ({
          body: { status: 'approved', team_name: 'Orbit', event_name: 'Spring Night' },
        }),
      },
      '#code=WDJB-MJHT',
    )
    await screen.findByRole('group', { name: 'Which team is this computer for?' })
    await user.click(screen.getByRole('checkbox'))
    expect(screen.getByRole('button', { name: 'Approve' })).toBeDisabled() // no team picked yet
    expect(screen.getByRole('button', { name: 'Approve' })).toHaveAccessibleDescription(
      'Pick a team and tick the box to approve.',
    )
    await user.click(screen.getByRole('radio', { name: 'Orbit (Spring Night)' }))
    await user.click(screen.getByRole('button', { name: 'Approve' }))
    await screen.findByRole('heading', { name: "You're connected" })
    expect(callTo(mock, '/api/creator/device/approve').body).toEqual({
      user_code: 'WDJB-MJHT',
      team_id: 'team-2',
    })
  })

  it('without a link, asks for the code and checks its shape first', async () => {
    const user = userEvent.setup()
    const { mock, container } = renderAt(signedIn(), {
      'POST /api/creator/device/lookup': () => ({
        status: 404,
        body: { detail: { code: 'code_not_found', message: "We can't find that code." } },
      }),
    })
    const input = await screen.findByRole('textbox', { name: 'Code from your terminal' })
    expect((await axePage(container)).violations).toEqual([])
    await user.type(input, 'hello')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    expect(screen.getByText(/Type the 8 letters your terminal shows/)).toBeVisible()
    expect(callTo(mock, '/api/creator/device/lookup').count).toBe(0)
    await user.clear(input)
    await user.type(input, 'bcdf ghjk')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    expect(await screen.findByText("We can't find that code.")).toBeVisible()
    // On the field, not a banner: marked invalid, focus back in it to fix.
    expect(input).toHaveAttribute('aria-invalid', 'true')
    expect(input).toHaveAccessibleDescription(/We can't find that code\./)
    expect(input).toHaveFocus()
    expect(callTo(mock, '/api/creator/device/lookup').body).toEqual({ user_code: 'BCDF-GHJK' })
  })

  it('sends signed-out people to sign in and keeps the code for when they come back', async () => {
    const { router } = renderAt(signedOut, {}, '#code=WDJB-MJHT')
    expect(await screen.findByRole('heading', { name: 'Sign in page' })).toBeVisible()
    expect(router.state.location.search).toBe('?next=%2Fdevice') // the code is not in the URL
    expect(takeRememberedCode()).toBe('WDJB-MJHT')
    expect(takeRememberedCode()).toBeNull() // used once
  })
})

describe('helpers', () => {
  it('normalises codes', () => {
    expect(normaliseCode(' wdjb-mjht ')).toBe('WDJB-MJHT')
    expect(normaliseCode('WDJBMJHT')).toBe('WDJB-MJHT')
    expect(normaliseCode('WDJB-MJH')).toBeNull()
    expect(normaliseCode('AEIO-UAEI')).toBeNull()
  })

  it('forgets a remembered code after 15 minutes', () => {
    rememberCode('WDJB-MJHT', 0)
    expect(takeRememberedCode(16 * 60 * 1000)).toBeNull()
  })

  it('guesses the OS', () => {
    expect(guessOs('Mozilla/5.0 (Windows NT 10.0; Win64; x64)')).toBe('windows')
    expect(guessOs('Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0)')).toBe('macos')
    expect(guessOs('Mozilla/5.0 (X11; Linux x86_64)')).toBe('linux')
  })
})

describe('the AI window on /device (#29)', () => {
  it('names the time zone it is shown in', () => {
    expect(formatWindow('2030-03-10T16:00:00Z', '2030-03-10T22:00:00Z', 'Asia/Beirut')).toBe(
      '10 Mar 2030, 18:00 to 11 Mar 2030, 00:00, your time (Asia/Beirut)',
    )
  })
})
