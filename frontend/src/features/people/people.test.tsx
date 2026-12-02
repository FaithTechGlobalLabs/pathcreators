import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { callTo, problem, signedIn, stubApi, type Reply } from '../../app/auth/testing'
import { axe } from '../../test/axe'
import { grantLabel, type Person } from './api'
import { nav } from './nav'
import { PeoplePage } from './PeoplePage'
import { routes } from './routes'

afterEach(() => {
  vi.unstubAllGlobals()
})

const ME = 'user-1'
const admin = signedIn({ id: ME, roles: ['admin', 'event-manager', 'participant'] })

function person(overrides: Partial<Person> = {}): Person {
  return {
    user_id: 'u-sam',
    email: 'sam@example.org',
    display_name: 'Sam Haddad',
    last_sign_in_at: '2030-01-02T10:00:00Z',
    disabled: false,
    invite_unproven: false,
    grants: [{ role: 'event-manager', event_id: 'ev-1', event_name: 'Build Night Beirut' }],
    ...overrides,
  }
}

const meAdmin = person({
  user_id: ME,
  email: 'maya@example.org',
  display_name: 'Maya Cohen',
  grants: [{ role: 'admin', event_id: null, event_name: null }],
})

function renderPage(api: Record<string, (init?: RequestInit) => Reply> = {}) {
  const mock = stubApi(admin, {
    'GET /api/admin/people': () => ({
      body: {
        people: [
          meAdmin,
          person(),
          person({
            user_id: 'u-lina',
            email: 'lina@example.org',
            display_name: 'Lina',
            grants: [],
            last_sign_in_at: null,
            invite_unproven: true,
          }),
        ],
        truncated: false,
      },
    }),
    'GET /api/events': () => ({ body: [{ id: 'ev-1', name: 'Build Night Beirut' }] }),
    ...api,
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/admin/people']}>
        <main>
          <PeoplePage />
        </main>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { mock, ...view }
}

function rowOf(name: string) {
  const row = screen.getByRole('rowheader', { name: new RegExp(name) }).closest('tr')
  if (!row) throw new Error(`no row for ${name}`)
  return within(row)
}

async function rowAction(user: ReturnType<typeof userEvent.setup>, name: string, action: string) {
  await user.click(screen.getByRole('button', { name: `Actions for ${name}` }))
  await user.click(await screen.findByRole('menuitem', { name: action }))
}

describe('People and roles (#48)', () => {
  it('is an admin-only page in the Admin group', () => {
    expect(nav).toMatchObject({ to: '/admin/people', group: 'admin', roles: ['admin'] })
    expect(routes[0]?.handle).toEqual({ auth: { roles: ['admin'] } })
  })

  it('lists people with their roles, in words', async () => {
    const { container } = renderPage()
    expect(await screen.findByRole('heading', { name: 'People and roles', level: 1 })).toBeVisible()
    await screen.findByRole('table', { name: 'People' })
    expect(rowOf('Sam Haddad').getByText('Event manager · Build Night Beirut')).toBeVisible()
    expect(rowOf('Maya Cohen').getByText('FaithTech admin')).toBeVisible()
    expect(rowOf('Lina').getByText('Participant')).toBeVisible()
    expect(rowOf('Lina').getByText('Never')).toBeVisible()
    expect(rowOf('Lina').getByText('Address not proven')).toBeVisible()
    expect((await axe(container)).violations).toEqual([])
  })

  it('labels every kind of grant', () => {
    expect(grantLabel({ role: 'event-manager', event_id: null, event_name: null })).toBe(
      'Event manager · every event',
    )
  })

  it('makes someone an event manager of one event', async () => {
    const user = userEvent.setup()
    const { mock } = renderPage({
      'POST /api/admin/people/grants': () => ({
        body: { person: person(), granted: true, created: false, wiped: false },
      }),
    })
    await screen.findByRole('table', { name: 'People' })
    await user.click(screen.getByRole('button', { name: 'Give someone a role' }))
    const dialog = await screen.findByRole('dialog', { name: 'Give someone a role' })
    await user.type(within(dialog).getByLabelText(/Email address/), 'Sam@Example.org')
    await user.selectOptions(within(dialog).getByLabelText('Event'), 'Build Night Beirut')
    // No typing needed for an event manager.
    expect(within(dialog).queryByLabelText(/to confirm/)).toBeNull()
    await user.click(within(dialog).getByRole('button', { name: 'Give role' }))
    await vi.waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull()
    })
    expect(callTo(mock, '/api/admin/people/grants').body).toEqual({
      email: 'sam@example.org',
      role: 'event-manager',
      event_id: 'ev-1',
      reclaim: false,
    })
  })

  it('making an admin asks for the address to be typed', async () => {
    const user = userEvent.setup()
    const { mock } = renderPage({
      'POST /api/admin/people/grants': () => ({
        body: { person: person(), granted: true, created: false, wiped: false },
      }),
    })
    await screen.findByRole('table', { name: 'People' })
    await rowAction(user, 'Sam Haddad', 'Give a role')
    const dialog = await screen.findByRole('dialog', { name: 'Give someone a role' })
    expect(within(dialog).getByLabelText(/Email address/)).toHaveValue('sam@example.org')
    await user.selectOptions(within(dialog).getByLabelText('Role'), 'FaithTech admin')
    const give = within(dialog).getByRole('button', { name: 'Give role' })
    expect(give).toBeDisabled()
    await user.type(within(dialog).getByLabelText(/to confirm/), 'sam@example.org')
    expect(give).toBeEnabled()
    await user.click(give)
    await vi.waitFor(() => {
      expect(callTo(mock, '/api/admin/people/grants').body).toMatchObject({
        role: 'admin',
        event_id: null,
      })
    })
  })

  it('an unproven invite account: refused, then wiped and granted after typing', async () => {
    const user = userEvent.setup()
    let call = 0
    const { mock } = renderPage({
      'POST /api/admin/people/grants': () => {
        call += 1
        return call === 1
          ? {
              status: 409,
              body: {
                detail: {
                  code: 'account_unproven',
                  message: 'lina@example.org has an account set up through an invite link.',
                },
              },
            }
          : { body: { person: person(), granted: true, created: false, wiped: true } }
      },
    })
    await screen.findByRole('table', { name: 'People' })
    await rowAction(user, 'Lina', 'Give a role')
    const dialog = await screen.findByRole('dialog', { name: 'Give someone a role' })
    await user.click(within(dialog).getByRole('button', { name: 'Give role' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      'has an account set up through an invite link',
    )
    expect(within(dialog).getByRole('button', { name: 'Give role' })).toBeDisabled()
    await user.click(within(dialog).getByRole('checkbox', { name: /Remove its password/ }))
    const wipe = within(dialog).getByRole('button', { name: 'Remove password and give role' })
    expect(wipe).toBeDisabled()
    await user.type(within(dialog).getByLabelText(/to confirm/), 'lina@example.org')
    await user.click(wipe)
    await vi.waitFor(() => {
      expect(callTo(mock, '/api/admin/people/grants', 1).body).toMatchObject({ reclaim: true })
    })
  })

  it('removes a manager role; your own admin role has no remove action', async () => {
    const user = userEvent.setup()
    const { mock } = renderPage({
      'POST /api/admin/people/u-sam/revoke': () => ({ body: person({ grants: [] }) }),
    })
    await screen.findByRole('table', { name: 'People' })
    await user.click(screen.getByRole('button', { name: 'Actions for Maya Cohen' }))
    expect((await screen.findAllByRole('menuitem')).map((i) => i.textContent)).toEqual([
      'Give a role',
    ])
    await user.keyboard('{Escape}')
    await rowAction(user, 'Sam Haddad', 'Remove Event manager · Build Night Beirut')
    const dialog = await screen.findByRole('dialog', {
      name: 'Remove Event manager · Build Night Beirut from Sam Haddad?',
    })
    await user.click(within(dialog).getByRole('button', { name: 'Remove role' }))
    await vi.waitFor(() => {
      expect(callTo(mock, '/api/admin/people/u-sam/revoke').body).toEqual({
        role: 'event-manager',
        event_id: 'ev-1',
      })
    })
  })

  it('says plainly when the list can’t load', async () => {
    renderPage({ 'GET /api/admin/people': () => problem(403, 'forbidden') })
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Only FaithTech admins can change roles.',
    )
  })
})
