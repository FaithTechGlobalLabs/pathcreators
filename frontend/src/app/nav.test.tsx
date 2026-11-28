import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { AppLayout } from './AppLayout'
import { signedIn, signedOut, stubApi } from './auth/testing'
import { collectNavItems, navItems, type NavItem } from './nav'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('nav registry (src/features/*/nav.ts)', () => {
  it('discovers nav items from feature folders, in order', () => {
    // Features add links over time, so check inclusion and order rather than a fixed list.
    const ids = navItems.map((i) => i.id)
    for (const id of ['status', 'console']) expect(ids).toContain(id)
    const orders = navItems.map((i) => i.order)
    expect(orders).toEqual([...orders].sort((a, b) => a - b))
    expect(ids.indexOf('status')).toBeLessThan(ids.indexOf('console'))
  })

  it('sorts by order, rejects duplicate ids and skips files without `nav`', () => {
    const warn = vi.fn()
    const items = collectNavItems(
      {
        '../features/b/nav.ts': { nav: { id: 'b', label: 'B', to: '/b', order: 20 } },
        '../features/a/nav.ts': {
          nav: [
            { id: 'a2', label: 'A2', to: '/a2', order: 30 },
            { id: 'a1', label: 'A1', to: '/a1', order: 10 },
          ],
        },
        '../features/wip/nav.ts': {},
      },
      { warn },
    )
    expect(items.map((i) => i.id)).toEqual(['a1', 'b', 'a2'])
    expect(warn).toHaveBeenCalledOnce()
    const dup: NavItem = { id: 'x', label: 'X', to: '/x', order: 0 }
    expect(() =>
      collectNavItems({
        '../features/1/nav.ts': { nav: dup },
        '../features/2/nav.ts': { nav: dup },
      }),
    ).toThrow(/used by/)
  })

  it('the shell renders whatever the registry holds, without editing AppLayout', () => {
    render(
      <MemoryRouter initialEntries={['/events']}>
        <AppLayout
          items={[
            { id: 'home', label: 'Home', to: '/', order: 0, end: true },
            { id: 'events', label: 'Events', to: '/events', order: 20 },
          ]}
        />
      </MemoryRouter>,
    )
    const nav = within(screen.getByRole('navigation', { name: 'Main' }))
    expect(nav.getAllByRole('link').map((a) => a.textContent)).toEqual(['Home', 'Events'])
    expect(nav.getByRole('link', { name: 'Events' })).toHaveClass('font-semibold')
    expect(nav.getByRole('link', { name: 'Home' })).not.toHaveClass('font-semibold')
  })

  it('shows the discovered items to whoever their `roles` allow', async () => {
    stubApi(signedIn({ roles: ['event-manager', 'participant'] }))
    render(
      <MemoryRouter>
        <AppLayout />
      </MemoryRouter>,
    )
    const nav = within(screen.getByRole('navigation', { name: 'Main' }))
    expect(nav.getByRole('link', { name: 'Status' })).toHaveAttribute('href', '/')
    expect(await nav.findByRole('link', { name: 'Console' })).toHaveAttribute('href', '/console')
  })

  it('hides items with `roles` from people without them', async () => {
    for (const session of [signedOut, signedIn()]) {
      stubApi(session)
      const { unmount } = render(
        <MemoryRouter>
          <AppLayout
            items={[
              { id: 'home', label: 'Home', to: '/', order: 0, end: true },
              {
                id: 'console',
                label: 'Console',
                to: '/console',
                order: 50,
                roles: ['event-manager'],
              },
            ]}
          />
        </MemoryRouter>,
      )
      const banner = within(screen.getByRole('banner'))
      // Wait until the session has loaded: the header then shows "Sign in" or the user.
      await banner.findByText(session.authenticated ? 'Maya Cohen' : 'Sign in')
      const nav = within(screen.getByRole('navigation', { name: 'Main' }))
      expect(nav.getByRole('link', { name: 'Home' })).toBeInTheDocument()
      expect(nav.queryByRole('link', { name: 'Console' })).not.toBeInTheDocument()
      unmount()
    }
  })

  it('admins see every item', async () => {
    stubApi(signedIn({ roles: ['admin', 'event-manager', 'participant'] }))
    render(
      <MemoryRouter>
        <AppLayout
          items={[{ id: 'x', label: 'Budgets', to: '/budgets', order: 1, roles: ['finance'] }]}
        />
      </MemoryRouter>,
    )
    expect(await screen.findByRole('link', { name: 'Budgets' })).toBeInTheDocument()
  })
})
