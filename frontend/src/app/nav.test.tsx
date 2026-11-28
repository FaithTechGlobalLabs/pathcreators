import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'

import { AppLayout } from './AppLayout'
import { collectNavItems, navItems, type NavItem } from './nav'

describe('nav registry (src/features/*/nav.ts)', () => {
  it('discovers nav items from feature folders, in order', () => {
    expect(navItems.map((i) => i.id)).toEqual(['status', 'console', 'gallery'])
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

  it('shows the discovered items by default', () => {
    render(
      <MemoryRouter>
        <AppLayout />
      </MemoryRouter>,
    )
    const nav = within(screen.getByRole('navigation', { name: 'Main' }))
    expect(nav.getByRole('link', { name: 'Status' })).toHaveAttribute('href', '/')
    expect(nav.getByRole('link', { name: 'Console' })).toHaveAttribute('href', '/console')
  })
})
