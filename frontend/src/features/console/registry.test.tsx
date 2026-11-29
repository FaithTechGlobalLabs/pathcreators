import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { signedIn, stubApi } from '../../app/auth/testing'
import { Console } from './Console'
import { collectPanels, consolePanels } from './registry'

const Stub = () => <p>stub panel</p>

afterEach(() => {
  vi.unstubAllGlobals()
})

function renderConsole(panels: Parameters<typeof Console>[0]['panels']) {
  stubApi(signedIn({ roles: ['event-manager'] }), { 'GET /api/events': () => ({ body: [] }) })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <Console panels={panels} />
    </QueryClientProvider>,
  )
}

describe('console panel registry', () => {
  it('discovers panel files', () => {
    expect(consolePanels.map((p) => p.id)).toContain('system-health')
  })

  it('sorts by order, then id, and rejects duplicates', () => {
    const panels = collectPanels({
      './panels/b.tsx': { panel: { id: 'b', title: 'B', order: 2, Component: Stub } },
      './panels/a.tsx': { panel: { id: 'a', title: 'A', order: 5, Component: Stub } },
    })
    expect(panels.map((p) => p.id)).toEqual(['b', 'a'])
    const p = { id: 'x', title: 'X', order: 0, Component: Stub }
    expect(() =>
      collectPanels({ './panels/1.tsx': { panel: p }, './panels/2.tsx': { panel: p } }),
    ).toThrow(/used by/)
  })

  it('skips "_" helpers and warns about (but survives) a file without `panel`', () => {
    const warn = vi.fn()
    const p = { id: 'ok', title: 'OK', order: 0, Component: Stub }
    const panels = collectPanels(
      { './panels/_utils.tsx': {}, './panels/wip.tsx': {}, './panels/ok.tsx': { panel: p } },
      { warn },
    )
    expect(panels.map((x) => x.id)).toEqual(['ok'])
    expect(warn).toHaveBeenCalledOnce()
    expect(warn.mock.calls[0]?.[0]).toMatch(/wip\.tsx does not export `panel`/)
  })

  it('renders each panel with its title', () => {
    renderConsole([{ id: 'p', title: 'Teams', order: 0, Component: Stub }])
    expect(screen.getByRole('heading', { name: 'Teams' })).toBeInTheDocument()
    expect(screen.getByText('stub panel')).toBeInTheDocument()
  })

  it('puts overview sections first, before the panels', () => {
    const Overview = () => <p>overview</p>
    renderConsole([
      { id: 'p', title: 'A panel', order: 0, Component: Stub },
      { id: 'o', title: 'Overview', order: 50, area: 'overview', Component: Overview },
    ])
    const headings = screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)
    expect(headings).toEqual(['Overview', 'A panel'])
  })

  it('lets a wide panel span both columns', () => {
    renderConsole([
      { id: 'w', title: 'Wide', order: 0, wide: true, Component: Stub },
      { id: 'n', title: 'Narrow', order: 1, Component: Stub },
    ])
    const section = (name: string) => screen.getByRole('heading', { name }).closest('section')
    expect(section('Wide')).toHaveClass('md:col-span-2')
    expect(section('Narrow')).not.toHaveClass('md:col-span-2')
  })

  it('discovers overview sections too', () => {
    const overview = consolePanels.filter((p) => p.area === 'overview').map((p) => p.id)
    // Other stories may add sections: check ours are there, overview first.
    expect(overview.slice(0, 2)).toEqual(['team-overview', 'intake-summary'])
    expect(overview).toContain('audit-log')
  })
})
