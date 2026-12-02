import { describe, expect, it } from 'vitest'

import {
  allowanceCents,
  centsInput,
  costCents,
  formatAllowance,
  formatCents,
  formatCost,
  typedCents,
} from './money'

describe('money in cents (#35)', () => {
  it('rounds what may be spent down, and what was spent up, the same way everywhere', () => {
    expect(allowanceCents(40.99432)).toBe(4099)
    expect(allowanceCents(40.989)).toBe(4098)
    expect(costCents(4.801)).toBe(481)
    // Float noise is not a cent: 40.99 is 4099 cents both ways.
    expect(allowanceCents(40.99)).toBe(4099)
    expect(costCents(40.99)).toBe(4099)
    expect(formatAllowance(50.749)).toBe('$50.74')
    expect(formatCost(50.741)).toBe('$50.75')
    expect(formatCents(123456)).toBe('$1,234.56')
    expect(formatCents(123456, { whole: true })).toBe('$1,235')
  })

  it('prefills an input without a float tail, and reads typed amounts as cents', () => {
    expect(centsInput(allowanceCents(40.99432))).toBe('40.99')
    expect(typedCents('40.99')).toBe(4099)
    expect(typedCents(' 12 ')).toBe(1200)
    expect(typedCents('')).toBeNaN()
    expect(typedCents('abc')).toBeNaN()
  })
})
