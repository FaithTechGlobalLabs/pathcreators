import { describe, expect, it, vi } from 'vitest'

import { collectEntries, isHelperFile, type RegistryEntry } from './registry'

interface Item extends RegistryEntry {
  label: string
}
const item = (id: string, order: number): Item => ({ id, order, label: id })

describe('collectEntries', () => {
  it('skips "_" helper files without warning', () => {
    const warn = vi.fn()
    const items = collectEntries<Item>(
      { './x/_shared.tsx': { helper: 1 }, './x/a.tsx': { thing: item('a', 1) } },
      'thing',
      'thing',
      { warn },
    )
    expect(items.map((i) => i.id)).toEqual(['a'])
    expect(warn).not.toHaveBeenCalled()
    expect(isHelperFile('./panels/_utils.tsx')).toBe(true)
    expect(isHelperFile('./panels/my_panel.tsx')).toBe(false)
  })

  it('warns about and skips a file without the export instead of crashing', () => {
    const warn = vi.fn()
    const items = collectEntries<Item>(
      { './x/wip.tsx': { somethingElse: 1 }, './x/b.tsx': { thing: item('b', 1) } },
      'thing',
      'thing',
      { warn },
    )
    expect(items.map((i) => i.id)).toEqual(['b'])
    expect(warn).toHaveBeenCalledOnce()
    expect(warn.mock.calls[0]?.[0]).toMatch(/wip\.tsx does not export `thing`/)
  })

  it('warns through console.warn by default in development', () => {
    const spy = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    expect(collectEntries({ './x/wip.tsx': {} }, 'thing', 'thing')).toEqual([])
    expect(spy).toHaveBeenCalledOnce()
    spy.mockRestore()
  })

  it('accepts arrays, sorts by order then id, and rejects duplicate ids', () => {
    const items = collectEntries<Item>(
      {
        './x/m.tsx': { thing: [item('c', 2), item('b', 2)] },
        './x/n.tsx': { thing: item('a', 9) },
      },
      'thing',
      'thing',
    )
    expect(items.map((i) => i.id)).toEqual(['b', 'c', 'a'])
    expect(() =>
      collectEntries(
        { './x/1.tsx': { thing: item('d', 0) }, './x/2.tsx': { thing: item('d', 1) } },
        'thing',
        'Thing',
      ),
    ).toThrow(/Thing id "d" is used by/)
  })
})
