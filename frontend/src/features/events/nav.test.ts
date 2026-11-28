import { describe, expect, it } from 'vitest'

import { navItems } from '../../app/nav'

describe('events nav item', () => {
  it('is registered for event managers, between Status and Console', () => {
    const ids = navItems.map((item) => item.id)
    expect(ids).toContain('events')
    expect(ids.indexOf('status')).toBeLessThan(ids.indexOf('events'))
    expect(ids.indexOf('events')).toBeLessThan(ids.indexOf('console'))
    expect(navItems.find((item) => item.id === 'events')?.roles).toEqual(['event-manager'])
  })
})
