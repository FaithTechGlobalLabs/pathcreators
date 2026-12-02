import { describe, expect, it } from 'vitest'

import { eventStatus } from '../features/console/layout/console-event'
import { APP_STATE } from '../features/team-page/sections/_status-api'
import { AI_BUDGET_METER_TEXT, AI_BUDGET_STATUS, DEPLOY_STATUS, EVENT_PHASE } from './status-labels'

describe('one status vocabulary (#23)', () => {
  it('has the agreed words', () => {
    expect(Object.values(DEPLOY_STATUS)).toEqual([
      'Not deployed yet',
      'Deploying',
      'Live',
      'Failed',
    ])
    expect(Object.values(AI_BUDGET_STATUS)).toEqual(['OK', 'Getting close', 'Limit reached'])
    expect(AI_BUDGET_METER_TEXT).toEqual({ warn: 'Getting close', danger: 'Limit reached' })
    expect(Object.values(EVENT_PHASE)).toEqual(['Upcoming', 'Live', 'Ended'])
  })

  it('the team page and the console use them', () => {
    expect(APP_STATE.never_deployed.label).toBe(DEPLOY_STATUS.never_deployed)
    expect(APP_STATE.live.label).toBe(DEPLOY_STATUS.live)
    const live = eventStatus({
      id: 'ev-1',
      name: 'Build Night',
      status: 'open',
      timezone: 'UTC',
      starts_at: '2030-03-10T16:00:00Z',
      ends_at: '2030-03-10T22:00:00Z',
    } as Parameters<typeof eventStatus>[0])
    expect(live.text).toBe(EVENT_PHASE.live)
  })
})
