import { describe, expect, it } from 'vitest'

import { formatAuditTime, humanCode, humanText, isIsoTime } from './audit-format'

describe('audit values in plain words (#37, #44)', () => {
  it('shows a moment in a named time zone, never raw ISO or UTC', () => {
    expect(formatAuditTime('2030-03-10T16:05:00Z', 'Asia/Beirut')).toBe(
      'Sun 10 Mar 2030, 18:05 (Asia/Beirut)',
    )
    expect(humanText('2030-03-10T16:05:00.123456+00:00', 'Asia/Beirut')).toBe(
      'Sun 10 Mar 2030, 18:05 (Asia/Beirut)',
    )
    expect(isIsoTime('Lamplight')).toBe(false)
  })

  it('reads stored codes as words and leaves ids out', () => {
    expect(humanCode('event_manager')).toBe('Event manager')
    expect(humanCode('event-manager')).toBe('Event manager')
    expect(humanCode('already_member')).toBe('Already member')
    expect(humanCode('Not a real team, sorry.')).toBe('Not a real team, sorry.')
    expect(humanCode('pool-1')).toBe('pool-1')
    expect(humanText('0b6e4a52-2b8f-4f3c-9d55-3c1b8f2f1e11')).toBeNull()
    expect(humanText('Lamplight')).toBe('Lamplight')
  })
})
