import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { Console } from './Console'
import { collectPanels, consolePanels } from './registry'

const Stub = () => <p>stub panel</p>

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
    render(<Console panels={[{ id: 'p', title: 'Teams', order: 0, Component: Stub }]} />)
    expect(screen.getByRole('heading', { name: 'Teams' })).toBeInTheDocument()
    expect(screen.getByText('stub panel')).toBeInTheDocument()
  })
})
