import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { signedIn, stubApi } from '../../app/auth/testing'
import { collectPanels, consolePanels, panelsFor } from './registry'
import { routes } from './routes'
import { consoleNavChildren, consoleSections } from './sections'

const Stub = () => <p>stub panel</p>

afterEach(() => {
  vi.unstubAllGlobals()
})

const EVENT = {
  id: '11111111-1111-4111-8111-111111111111',
  name: 'Build Night Beirut',
  status: 'open',
  timezone: 'UTC',
  starts_at: '2030-03-10T16:00:00Z',
  ends_at: '2030-03-10T23:30:00Z',
}

function renderAt(path: string) {
  stubApi(signedIn({ roles: ['event-manager'] }), {
    'GET /api/events': () => ({ body: [EVENT] }),
  })
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
  return router
}

describe('console sections and panel registry', () => {
  it('discovers panel files, each in a known section', () => {
    const ids = consolePanels.map((p) => p.id)
    for (const id of ['overview', 'team-overview', 'help-inbox', 'audit-log', 'invite-people']) {
      expect(ids).toContain(id)
    }
    const sections = new Set(consoleSections.map((s) => s.id))
    for (const panel of consolePanels) expect(sections).toContain(panel.section)
    // System health is an admin page now (/status), not part of the manager console (C-14).
    expect(ids).not.toContain('system-health')
  })

  it('gives every section a page and a sidebar link, the overview first', () => {
    expect(consoleNavChildren[0]).toEqual({ to: '/console', label: 'Overview', end: true })
    expect(consoleNavChildren.map((c) => c.to)).toEqual(
      expect.arrayContaining([
        '/console/teams',
        '/console/help',
        '/console/alerts',
        '/console/audit',
        '/console/invites',
        '/console/close-out',
      ]),
    )
    for (const section of consoleSections) {
      expect(panelsFor(section.id).length, section.id).toBeGreaterThan(0)
    }
  })

  it('sorts by order, then id, and rejects duplicates', () => {
    const panels = collectPanels({
      './panels/b.tsx': {
        panel: { id: 'b', title: 'B', order: 2, section: 'help', Component: Stub },
      },
      './panels/a.tsx': {
        panel: { id: 'a', title: 'A', order: 5, section: 'help', Component: Stub },
      },
    })
    expect(panels.map((p) => p.id)).toEqual(['b', 'a'])
    const p = { id: 'x', title: 'X', order: 0, section: 'help' as const, Component: Stub }
    expect(() =>
      collectPanels({ './panels/1.tsx': { panel: p }, './panels/2.tsx': { panel: p } }),
    ).toThrow(/used by/)
  })

  it('skips "_" helpers and warns about (but survives) a file without `panel`', () => {
    const warn = vi.fn()
    const p = { id: 'ok', title: 'OK', order: 0, section: 'help' as const, Component: Stub }
    const panels = collectPanels(
      { './panels/_utils.tsx': {}, './panels/wip.tsx': {}, './panels/ok.tsx': { panel: p } },
      { warn },
    )
    expect(panels.map((x) => x.id)).toEqual(['ok'])
    expect(warn).toHaveBeenCalledOnce()
    expect(warn.mock.calls[0]?.[0]).toMatch(/wip\.tsx does not export `panel`/)
  })

  it('renders each section as its own page, titled, with the event picker in the header', async () => {
    renderAt('/console/invites')
    expect(await screen.findByRole('heading', { level: 1, name: 'Invite people' })).toBeVisible()
    expect((await screen.findAllByText('Build Night Beirut'))[0]).toBeVisible()
    // On phones the sections are tabs under the header (the sidebar lists them on desktop).
    const tabs = screen.getByRole('navigation', { name: 'Console sections' })
    expect(tabs).toBeInTheDocument()
  })

  it('opens old one-page links (#panel-…) on the section that replaced the panel', async () => {
    const router = renderAt('/console#panel-help-inbox')
    expect(await screen.findByRole('heading', { level: 1, name: 'Help requests' })).toBeVisible()
    expect(router.state.location.pathname).toBe('/console/help')
  })

  it('sends unknown sections to the overview', async () => {
    const router = renderAt('/console/nope')
    expect(await screen.findByRole('heading', { level: 1, name: 'Overview' })).toBeVisible()
    expect(router.state.location.pathname).toBe('/console')
  })

  it('keeps the chosen event in the address', async () => {
    const router = renderAt(`/console/teams?event=${EVENT.id}`)
    expect(await screen.findByRole('heading', { level: 1, name: 'Teams' })).toBeVisible()
    expect(router.state.location.search).toBe(`?event=${EVENT.id}`)
    const links = screen.getByRole('navigation', { name: 'Console sections' })
    expect(links.querySelector('a[href="/console/help?event=' + EVENT.id + '"]')).not.toBeNull()
  })
})
