import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { callTo, signedIn, stubApi, type Reply } from '../../../app/auth/testing'
import { axe } from '../../../test/axe'
import { Console } from '../Console'
import { consolePanels } from '../registry'
import type { InviteLink, MadeLink } from './_invite-people-api'
import { panel } from './invite-people'

afterEach(() => {
  vi.unstubAllGlobals()
})

const EVENT_ID = '11111111-1111-4111-8111-111111111111'
const URL = 'http://127.0.0.1:5173/invite#token=abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG'

/** The JSON body of the first POST to `path` (GETs of the same path are skipped). */
function postBody(mock: ReturnType<typeof stubApi>, path: string): unknown {
  const call = mock.mock.calls.find(([input, init]) => {
    const url =
      typeof input === 'string' ? input : input instanceof Request ? input.url : input.href
    return new globalThis.URL(url, 'http://localhost').pathname === path && init?.method === 'POST'
  })
  const body = call?.[1]?.body
  return typeof body === 'string' ? (JSON.parse(body) as unknown) : undefined
}

function link(overrides: Partial<InviteLink> = {}): InviteLink {
  return {
    id: 'link-1',
    purpose: 'setup',
    role: 'participant',
    role_label: 'Participant',
    event_id: EVENT_ID,
    event_name: 'Build Night Beirut',
    email: 'maya@example.org',
    created_by_name: 'Root',
    created_at: '2030-03-01T10:00:00Z',
    expires_at: '2030-03-08T10:00:00Z',
    used_at: null,
    used_by_name: null,
    revoked_at: null,
    status: 'open',
    ...overrides,
  }
}

function made(overrides: Partial<MadeLink> = {}): MadeLink {
  return { ...link(), url: URL, ...overrides }
}

function renderPanel(roles: string[], routes: Record<string, (init?: RequestInit) => Reply>) {
  const mock = stubApi(signedIn({ roles }), {
    'GET /api/events': () => ({
      body: [
        {
          id: EVENT_ID,
          name: 'Build Night Beirut',
          status: 'open',
          timezone: 'UTC',
          starts_at: '2030-03-10T16:00:00Z',
          ends_at: '2030-03-10T23:30:00Z',
        },
      ],
    }),
    ...routes,
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <main>
        <Console panels={[panel]} />
      </main>
    </QueryClientProvider>,
  )
  return { mock, ...view }
}

describe('invite people panel (X-8)', () => {
  it('is registered as the console section "Invite people"', () => {
    expect(panel).toMatchObject({ id: 'invite-people', title: 'Invite people', section: 'invites' })
    expect(consolePanels.map((p) => p.id)).toContain('invite-people')
  })

  it('an admin makes a link locked to someone, copies it once, then sees it listed', async () => {
    let listed: InviteLink[] = []
    const { mock, container } = renderPanel(['admin', 'event-manager', 'participant'], {
      'GET /api/invites': () => ({ body: { links: listed, can_make_manager_links: true } }),
      'POST /api/invites': () => {
        listed = [link()]
        return { status: 201, body: { links: [made()] } }
      },
    })
    const user = userEvent.setup()
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })

    expect(
      await screen.findByText('Links you make show here until someone uses them.'),
    ).toBeVisible()
    expect(screen.getByRole('radio', { name: /Someone specific \(recommended\)/ })).toBeChecked()
    expect(await axe(container)).toHaveNoViolations()

    await user.click(screen.getByRole('button', { name: 'Make the link' }))
    const email = screen.getByRole('textbox', { name: 'Their email address' })
    expect(email).toHaveFocus()
    expect(email).toHaveAccessibleDescription(/Add their email address/)

    await user.type(email, 'maya@example.org')
    await user.click(screen.getByRole('button', { name: 'Make the link' }))
    expect(await screen.findByText('Copy this link now.')).toBeVisible()
    expect(screen.getByTestId('invite-url')).toHaveValue(URL)
    expect(postBody(mock, '/api/invites')).toEqual({
      role: 'participant',
      event_id: EVENT_ID,
      email: 'maya@example.org',
      days: 7,
      count: 1,
    })
    await user.click(screen.getByRole('button', { name: 'Copy link' }))
    expect(writeText).toHaveBeenCalledWith(URL)
    // The toast says so (the app's Toaster); the button shows a check mark meanwhile.
    expect(screen.getByRole('button', { name: 'Copy link' })).toHaveAttribute('data-copied')
    expect(await axe(container)).toHaveNoViolations()

    await user.click(screen.getByRole('button', { name: "I've copied them" }))
    expect(screen.queryByTestId('invite-url')).toBeNull() // shown once
    const open = await screen.findByRole('list', { name: 'Open invite links' })
    expect(
      within(open).getByText(/maya@example.org: Participant, Build Night Beirut/),
    ).toBeInTheDocument()
  })

  it('unlocked links for anyone, several at once', async () => {
    const { mock } = renderPanel(['admin', 'event-manager', 'participant'], {
      'GET /api/invites': () => ({ body: { links: [], can_make_manager_links: true } }),
      'POST /api/invites': () => ({
        status: 201,
        body: { links: [made({ id: 'a', email: null }), made({ id: 'b', email: null })] },
      }),
    })
    const user = userEvent.setup()
    await user.click(await screen.findByRole('radio', { name: /Anyone you hand it to/ }))
    expect(screen.getByText(/its owner takes the account back/)).toBeVisible()
    const howMany = screen.getByRole('spinbutton', { name: 'How many links' })
    await user.clear(howMany)
    await user.type(howMany, '2')
    await user.click(screen.getByRole('button', { name: 'Make links' }))
    expect(await screen.findAllByTestId('invite-url')).toHaveLength(2)
    expect(screen.getByText('Link 1 of 2, for anyone you hand it to')).toBeInTheDocument()
    expect(postBody(mock, '/api/invites')).toMatchObject({ email: null, count: 2 })
  })

  it('event-manager links are always locked to an address', async () => {
    renderPanel(['admin', 'event-manager', 'participant'], {
      'GET /api/invites': () => ({ body: { links: [], can_make_manager_links: true } }),
    })
    const user = userEvent.setup()
    await user.click(await screen.findByRole('radio', { name: /Anyone you hand it to/ }))
    await user.selectOptions(
      screen.getByRole('combobox', { name: 'They join as' }),
      'Event manager',
    )
    expect(screen.getByRole('radio', { name: /Anyone you hand it to/ })).toBeDisabled()
    expect(screen.getByRole('radio', { name: /Someone specific/ })).toBeChecked()
    expect(screen.getByRole('textbox', { name: 'Their email address' })).toBeVisible()
    expect(screen.getByRole('radio', { name: 'Every event' })).toBeInTheDocument()
  })

  it('revokes an open link after confirming', async () => {
    let listed = [link()]
    const { mock } = renderPanel(['admin', 'event-manager', 'participant'], {
      'GET /api/invites': () => ({ body: { links: listed, can_make_manager_links: true } }),
      'POST /api/invites/link-1/revoke': () => {
        listed = []
        return { body: link({ status: 'revoked', revoked_at: '2030-03-02T10:00:00Z' }) }
      },
    })
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: /^Revoke the link for maya/ }))
    await user.click(await screen.findByRole('button', { name: 'Revoke the link' }))
    await waitFor(() => {
      expect(callTo(mock, '/api/invites/link-1/revoke').count).toBe(1)
    })
    expect(
      await screen.findByText('Links you make show here until someone uses them.'),
    ).toBeVisible()
  })

  it('admins make a password reset link, shown once', async () => {
    const { mock } = renderPanel(['admin', 'event-manager', 'participant'], {
      'GET /api/invites': () => ({ body: { links: [], can_make_manager_links: true } }),
      'POST /api/invites/reset': () => ({
        status: 201,
        body: made({ purpose: 'reset', role: null, role_label: null, event_id: null }),
      }),
    })
    const user = userEvent.setup()
    const section = await screen.findByRole('region', { name: "Reset someone's password" })
    await user.type(within(section).getByRole('textbox'), 'maya@example.org')
    await user.click(within(section).getByRole('button', { name: 'Make a reset link' }))
    expect(await within(section).findByTestId('invite-url')).toHaveValue(URL)
    expect(within(section).getByText(/works once, for 24 hours/)).toBeVisible()
    expect(callTo(mock, '/api/invites/reset').body).toEqual({ email: 'maya@example.org' })
  })

  it('event managers: participant links and reset links for their event only (#18)', async () => {
    const { mock } = renderPanel(['participant'], {
      'GET /api/invites': () => ({ body: { links: [], can_make_manager_links: false } }),
      'POST /api/invites/reset': () => ({
        status: 201,
        body: made({ purpose: 'reset', role: null, role_label: null }),
      }),
    })
    expect(await screen.findByRole('heading', { name: 'Make invite links' })).toBeVisible()
    expect(screen.queryByRole('combobox', { name: 'They join as' })).toBeNull()
    const section = await screen.findByRole('region', { name: "Reset someone's password" })
    expect(within(section).getByText(/For participants of this event/)).toBeVisible()
    const user = userEvent.setup()
    await user.type(within(section).getByRole('textbox'), 'maya@example.org')
    await user.click(within(section).getByRole('button', { name: 'Make a reset link' }))
    expect(await within(section).findByTestId('invite-url')).toHaveValue(URL)
    expect(callTo(mock, '/api/invites/reset').body).toEqual({
      email: 'maya@example.org',
      event_id: EVENT_ID,
    })
    expect(screen.queryByRole('radio', { name: 'No particular event' })).toBeNull()
    // The link is for the event chosen at the top of the console (one picker, C-06).
    expect(screen.getByText(/change the event at the top of the page/)).toBeVisible()
  })
})
