import { QueryClient } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'

import { formOf, maxBudgetWords, quotaChanges, type TeamQuota } from './_actions-api'
import { restoreAction, suspendAction } from './_team-action-defs'

const ctx = { client: new QueryClient(), run: vi.fn(() => Promise.resolve()) }
const team = (builders: number) => ({ id: 'team-1', name: 'Lamplight', builders })

describe('Pause AI wording (#22, #36)', () => {
  it('one wording for a team and a person, and the right verb for one builder', () => {
    const one = suspendAction(ctx, { eventId: 'ev-1', team: team(1) })
    expect(one.label).toBe('Pause AI')
    expect(one.accessibleLabel).toBe('Pause AI for Lamplight')
    expect(one.config.title).toBe('Pause AI for Lamplight?')
    expect(one.config.confirmLabel).toBe('Pause AI')
    expect(one.config.impact).toBe('1 builder on Lamplight loses AI on their next prompt.')
    expect(one.config.confirmText).toBe('Lamplight')
    expect(suspendAction(ctx, { eventId: 'ev-1', team: team(3) }).config.impact).toBe(
      '3 builders on Lamplight lose AI on their next prompt.',
    )
    const person = suspendAction(ctx, {
      eventId: 'ev-1',
      team: team(3),
      member: { user_id: 'u-1', display_name: 'Maya' },
    })
    expect(person.accessibleLabel).toBe('Pause AI for Maya')
    expect(person.config.confirmText).toBeUndefined()
    expect(restoreAction(ctx, { eventId: 'ev-1', team: team(3) }).accessibleLabel).toBe(
      'Restore AI for Lamplight',
    )
  })
})

describe('the AI budget in cents (#35)', () => {
  const quota = {
    team_name: 'Lamplight',
    budget_usd: 40.99432,
    max_budget_usd: 40.99432,
    used_usd: 0,
    token_limit: 1000,
    request_limit: 100,
    rate_per_minute: 10,
    burst: 5,
    max_concurrent: 2,
  } as unknown as TeamQuota

  it('prefills whole cents, rounded down like the maximum it is shown with', () => {
    expect(formOf(quota).budget_usd).toBe('40.99')
    expect(maxBudgetWords(quota)).toContain('can have is $40.99:')
  })

  it('accepts the maximum it shows, and refuses a cent more', () => {
    const form = formOf(quota)
    expect(quotaChanges(quota, { ...form, budget_usd: '40.99' }).body).toEqual({})
    expect(quotaChanges(quota, { ...form, budget_usd: '40.5' }).body).toEqual({
      budget_usd: '40.50',
    })
    expect(quotaChanges(quota, { ...form, budget_usd: '41.00' }).problems.budget_usd).toBe(
      maxBudgetWords(quota),
    )
  })
})
