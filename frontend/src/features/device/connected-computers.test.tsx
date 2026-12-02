import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { callTo, CSRF, signedIn, stubApi, type Reply } from '../../app/auth/testing'
import { axe } from '../../test/axe'
import type { CreatorSignIn } from './api'
import { ConnectedComputers } from './ConnectedComputers'

afterEach(() => {
  vi.unstubAllGlobals()
})

function signIn(overrides: Partial<CreatorSignIn> = {}): CreatorSignIn {
  return {
    id: 'si-1',
    client_name: 'Creator 0.3.0 on macOS (arm64)',
    device_name: 'dans-macbook',
    team: { id: 'team-1', name: 'Lamplight', status: 'approved' },
    event_id: 'ev-1',
    event_name: 'Build Night',
    created_at: '2030-03-10T16:05:00Z',
    last_used_at: new Date(Date.now() - 5 * 60_000).toISOString(),
    access_ends_at: '2030-03-10T22:30:00Z',
    active: true,
    ...overrides,
  }
}

function renderList(routes: Record<string, (init?: RequestInit) => Reply>) {
  const api = stubApi(signedIn(), routes)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <main>
        <ConnectedComputers />
      </main>
    </QueryClientProvider>,
  )
  return { api, ...view }
}

describe('your devices (Creator sign-ins)', () => {
  it('lists each computer with its team and when it was used, and signs one out', async () => {
    const other = signIn({
      id: 'si-2',
      device_name: null,
      client_name: 'Creator 0.2.1 on Windows (x64)',
      active: false,
      last_used_at: null,
    })
    const { api, container } = renderList({
      'GET /api/creator/sign-ins': () => ({ body: { sign_ins: [signIn(), other] } }),
      'DELETE /api/creator/sign-ins/si-1': () => ({ body: { sign_ins: [other] } }),
    })
    const list = await screen.findByRole('list', { name: 'Computers signed in to Creator' })
    const rows = within(list).getAllByRole('listitem')
    expect(rows).toHaveLength(2)
    expect(rows[0]).toHaveTextContent('dans-macbook')
    expect(rows[0]).toHaveTextContent('Active')
    expect(rows[0]).toHaveTextContent('for Lamplight at Build Night')
    expect(rows[0]).toHaveTextContent('Last used 5 minutes ago.')
    expect(rows[1]).toHaveTextContent('Creator 0.2.1 on Windows (x64)')
    expect(rows[1]).toHaveTextContent('Access ended')
    expect(rows[1]).toHaveTextContent('Not used yet.')
    expect(await axe(container)).toHaveNoViolations()

    await userEvent.click(screen.getByRole('button', { name: 'Sign out dans-macbook' }))
    const dialog = await screen.findByRole('dialog', { name: 'Sign out this computer?' })
    expect(callTo(api, '/api/creator/sign-ins/si-1').count).toBe(0) // nothing before the confirm
    await userEvent.click(within(dialog).getByRole('button', { name: 'Sign it out' }))
    await waitFor(() => {
      expect(screen.getAllByRole('listitem')).toHaveLength(1)
    })
    expect(screen.queryByText('dans-macbook')).toBeNull()
    const sent = callTo(api, '/api/creator/sign-ins/si-1')
    expect(sent.count).toBe(1)
    expect(sent.headers.get('X-CSRF-Token')).toBe(CSRF)
  })

  it('says how a computer gets here when there is none', async () => {
    renderList({ 'GET /api/creator/sign-ins': () => ({ body: { sign_ins: [] } }) })
    expect(await screen.findByRole('heading', { name: 'No computers connected' })).toBeVisible()
    expect(screen.getByText(/creator login/)).toBeVisible()
  })

  it('shows the empty state on a server without the list yet', async () => {
    // TODO(api): remove with the 404 fallback in fetchSignIns.
    renderList({})
    expect(await screen.findByRole('heading', { name: 'No computers connected' })).toBeVisible()
  })

  it('offers to try again when the list fails', async () => {
    renderList({ 'GET /api/creator/sign-ins': () => ({ status: 500, body: {} }) })
    expect(await screen.findByRole('alert')).toHaveTextContent(/couldn't load your computers/)
    expect(screen.getByRole('button', { name: 'Try again' })).toBeVisible()
  })
})
