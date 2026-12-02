import { render, screen, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { AppLayout } from './AppLayout'
import { signedIn, stubApi } from './auth/testing'
import { collectNavItems, groupNavItems, navItems, type NavItem } from './nav'

function renderShell(items?: NavItem[], path = '/') {
  const router = createMemoryRouter(
    [{ path: '/', element: <AppLayout items={items} />, children: [{ path: '*', element: null }] }],
    { initialEntries: [path] },
  )
  return render(<RouterProvider router={router} />)
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('nav registry (src/features/*/nav.ts)', () => {
  it('discovers nav items from feature folders, in order', () => {
    // Features add links over time, so check inclusion and order rather than a fixed list.
    const ids = navItems.map((i) => i.id)
    for (const id of ['home', 'teams', 'console', 'events', 'status']) expect(ids).toContain(id)
    const orders = navItems.map((i) => i.order)
    expect(orders).toEqual([...orders].sort((a, b) => a - b))
    expect(ids.indexOf('home')).toBeLessThan(ids.indexOf('console'))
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

  it('every item has an icon (the collapsed rail shows only icons) and a known group', () => {
    for (const item of navItems) {
      expect(item.icon, item.id).toBeDefined()
      expect(['main', 'manage', 'admin']).toContain(item.group ?? 'main')
    }
  })

  it('groups items: everyone’s pages, then Manage, then Admin; empty groups left out', () => {
    const groups = groupNavItems([
      { id: 'a', label: 'A', to: '/a', order: 1, group: 'admin' },
      { id: 'h', label: 'H', to: '/', order: 0 },
    ])
    expect(groups.map((g) => [g.id, g.label, g.items.map((i) => i.id)])).toEqual([
      ['main', undefined, ['h']],
      ['admin', 'Admin', ['a']],
    ])
  })

  it('puts the status page under Admin, and the gallery link only for admins in dev', async () => {
    const status = navItems.find((i) => i.id === 'status')
    expect(status).toMatchObject({ to: '/status', group: 'admin', roles: ['admin'] })
    const { galleryNav } = await import('../features/gallery/nav')
    expect(galleryNav(false)).toEqual([])
    expect(galleryNav(true)[0]).toMatchObject({ roles: ['admin'], linkOnly: true })
  })

  it('the shell renders whatever the registry holds, without editing AppLayout', async () => {
    stubApi(signedIn())
    renderShell(
      [
        { id: 'home', label: 'Home', to: '/', order: 0, end: true },
        { id: 'events', label: 'Events', to: '/events', order: 20 },
      ],
      '/events',
    )
    await screen.findByRole('button', { name: /Maya Cohen/ })
    const nav = within(screen.getByRole('navigation', { name: 'Main' }))
    expect(nav.getAllByRole('link').map((a) => a.textContent)).toEqual(['Home', 'Events'])
    expect(nav.getByRole('link', { name: 'Events' })).toHaveAttribute('aria-current', 'page')
    expect(nav.getByRole('link', { name: 'Home' })).not.toHaveAttribute('aria-current')
  })

  it('shows the discovered items to whoever their `roles` allow', async () => {
    stubApi(signedIn({ roles: ['event-manager', 'participant'] }))
    renderShell()
    await screen.findByRole('button', { name: /Maya Cohen/ })
    const nav = within(screen.getByRole('navigation', { name: 'Main' }))
    expect(nav.getByRole('link', { name: 'Home' })).toHaveAttribute('href', '/')
    expect(nav.getByRole('link', { name: /^Console/ })).toHaveAttribute('href', '/console')
    expect(nav.queryByRole('link', { name: 'System status' })).not.toBeInTheDocument()
  })

  it('hides items with `roles` from people without them', async () => {
    for (const session of [signedIn()]) {
      stubApi(session)
      const { unmount } = renderShell([
        { id: 'home', label: 'Home', to: '/', order: 0, end: true },
        {
          id: 'console',
          label: 'Console',
          to: '/console',
          order: 50,
          roles: ['event-manager'],
        },
      ])
      // Wait until the session has loaded: the sidebar then shows the person.
      await screen.findByRole('button', { name: /Maya Cohen/ })
      const nav = within(screen.getByRole('navigation', { name: 'Main' }))
      expect(nav.getByRole('link', { name: 'Home' })).toBeInTheDocument()
      expect(nav.queryByRole('link', { name: 'Console' })).not.toBeInTheDocument()
      unmount()
    }
  })

  it('admins see every item', async () => {
    stubApi(signedIn({ roles: ['admin', 'event-manager', 'participant'] }))
    renderShell([{ id: 'x', label: 'Budgets', to: '/budgets', order: 1, roles: ['finance'] }])
    expect(await screen.findByRole('link', { name: 'Budgets' })).toBeInTheDocument()
  })
})
