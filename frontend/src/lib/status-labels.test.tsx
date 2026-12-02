import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { Meter } from '../components/ui/meter'
import { eventStatus } from '../features/console/layout/console-event'
import { eventPhase as listPhase } from '../features/events/phase'
import { phaseOf } from '../features/team-page/layout/phase'
import { APP_STATE } from '../features/team-page/sections/_status-api'
import { makeTeam } from '../features/teams/testing'
import {
  AI_BUDGET_METER_TEXT,
  AI_BUDGET_STATUS,
  aiAccessLine,
  DEPLOY_STATUS,
  EVENT_PHASE,
  eventPhase,
  phaseFromApi,
} from './status-labels'

describe('one status vocabulary (#23)', () => {
  it('has the agreed words', () => {
    expect(Object.values(DEPLOY_STATUS)).toEqual([
      'Not deployed yet',
      'Deploying',
      'Live',
      'Failed',
    ])
    expect(Object.values(AI_BUDGET_STATUS)).toEqual(['OK', 'Getting close', 'Limit reached'])
    expect(AI_BUDGET_METER_TEXT).toEqual({
      ok: 'OK',
      warn: 'Getting close',
      danger: 'Limit reached',
    })
    expect(Object.values(EVENT_PHASE)).toEqual(['Upcoming', 'Live', 'Ended'])
  })

  it('the team page and the console use them', () => {
    expect(APP_STATE.never_deployed.label).toBe(DEPLOY_STATUS.never_deployed)
    expect(APP_STATE.live.label).toBe(DEPLOY_STATUS.live)
    const live = eventStatus(
      {
        id: 'ev-1',
        name: 'Build Night',
        status: 'open',
        timezone: 'UTC',
        starts_at: '2030-03-10T16:00:00Z',
        ends_at: '2030-03-10T22:00:00Z',
        window_opens_at: '2030-03-10T16:00:00Z',
        window_closes_at: '2030-03-10T22:00:00Z',
        window_closed_early_at: null,
      } as Parameters<typeof eventStatus>[0],
      Date.parse('2030-03-10T18:00:00Z'),
    )
    expect(live.text).toBe(EVENT_PHASE.live)
    expect(live.ai).toBe('AI open until 22:00')
  })

  it('an AI budget meter says "OK" under the warning threshold', () => {
    render(
      <Meter
        label="AI budget"
        value={12}
        max={100}
        thresholds={{ warn: 80, danger: 100 }}
        stateText={AI_BUDGET_METER_TEXT}
        valueText="12% used"
      />,
    )
    expect(screen.getByText('OK ·')).toBeVisible()
    expect(screen.getByRole('meter', { name: 'AI budget' })).toHaveAttribute(
      'aria-valuetext',
      '12% used. OK',
    )
  })
})

describe('one event-phase rule, the same on every screen', () => {
  const event = {
    timezone: 'UTC',
    starts_at: '2030-03-10T16:00:00Z',
    ends_at: '2030-03-10T22:00:00Z',
    window_opens_at: '2030-03-10T15:00:00Z',
    window_closes_at: '2030-03-10T22:00:00Z',
  }
  const at = (iso: string) => Date.parse(iso)

  it('is Upcoming before the start, Live until the end, Ended after', () => {
    expect(eventPhase(event, at('2030-03-10T15:30:00Z'))).toBe('upcoming')
    expect(eventPhase(event, at('2030-03-10T16:00:00Z'))).toBe('live')
    expect(eventPhase(event, at('2030-03-10T22:00:00Z'))).toBe('ended')
  })

  it('closing AI access early leaves the event Live, with "AI closed early" apart from it', () => {
    const closedEarly = { ...event, window_closes_at: '2030-03-10T18:00:00Z', closed_early: true }
    const now = at('2030-03-10T19:00:00Z')
    expect(eventPhase(closedEarly, now)).toBe('live')
    expect(aiAccessLine(closedEarly, now)).toBe('AI closed early')
  })

  it('extending AI access past the end keeps the event Live until it closes', () => {
    const extended = { ...event, window_closes_at: '2030-03-10T23:30:00Z' }
    expect(eventPhase(extended, at('2030-03-10T23:00:00Z'))).toBe('live')
    expect(aiAccessLine(extended, at('2030-03-10T23:00:00Z'))).toBe('AI open until 23:30')
    expect(eventPhase(extended, at('2030-03-10T23:30:00Z'))).toBe('ended')
    expect(aiAccessLine(extended, at('2030-03-10T23:30:00Z'))).toBe('AI closed')
  })

  it('the AI line says when it opens, with the day when it is not today', () => {
    expect(aiAccessLine(event, at('2030-03-09T12:00:00Z'))).toBe('AI opens Sun 10 Mar, 15:00')
    expect(aiAccessLine(event, at('2030-03-10T12:00:00Z'))).toBe('AI opens 15:00')
    expect(aiAccessLine({ ...event, window_opens_at: null })).toBeNull()
  })

  it('the API phase maps onto the same words', () => {
    expect(phaseFromApi('past')).toBe('ended')
    expect(phaseFromApi('live')).toBe('live')
    expect(phaseFromApi('upcoming')).toBe('upcoming')
  })

  it('events list, event page, console and team page agree when AI access was extended', () => {
    const extended = { ...event, window_closes_at: '2030-03-10T23:30:00Z' }
    const now = at('2030-03-10T23:00:00Z')
    // events list and event page
    expect(listPhase(extended, now)).toBe('live')
    // console header
    const consoleState = eventStatus(
      {
        ...extended,
        id: 'ev-1',
        name: 'Build Night',
        status: 'open',
        window_closed_early_at: null,
      } as Parameters<typeof eventStatus>[0],
      now,
    )
    expect(consoleState.text).toBe('Live')
    // team page header
    const team = makeTeam({ event: { ...makeTeam().event, ...extended } })
    expect(phaseOf(team, undefined, new Date(now)).label).toBe('Live')
  })

  it('...and when AI access was closed early', () => {
    const closed = { ...event, window_closes_at: '2030-03-10T18:00:00Z' }
    const now = at('2030-03-10T19:00:00Z')
    expect(listPhase(closed, now)).toBe('live')
    const consoleState = eventStatus(
      {
        ...closed,
        id: 'ev-1',
        name: 'Build Night',
        status: 'ended',
        window_closed_early_at: '2030-03-10T18:00:00Z',
      } as Parameters<typeof eventStatus>[0],
      now,
    )
    expect(consoleState).toMatchObject({ text: 'Live', ai: 'AI closed early' })
    const team = makeTeam({ event: { ...makeTeam().event, ...closed } })
    expect(phaseOf(team, undefined, new Date(now))).toMatchObject({
      label: 'Live',
      ai: 'AI closed',
    })
  })
})
