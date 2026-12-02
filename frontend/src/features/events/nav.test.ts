import { describe, expect, it } from 'vitest'

import { navItems } from '../../app/nav'

describe('events nav item', () => {
  it('is registered for event managers, in the Manage group after Console', () => {
    const ids = navItems.map((item) => item.id)
    expect(ids).toContain('events')
    expect(ids.indexOf('console')).toBeLessThan(ids.indexOf('events'))
    const events = navItems.find((item) => item.id === 'events')
    expect(events?.roles).toEqual(['event-manager'])
    expect(events?.group).toBe('manage')
  })
})
