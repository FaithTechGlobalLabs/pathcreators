import { fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { describe, expect, it } from 'vitest'

import type { EventItem } from './api'
import { AmountInput } from './AmountInput'
import { formatShortRange, zoneLabel } from './format'
import { overCapacity } from './helpers'
import { eventPhase, relativeTime } from './phase'
import { addMinutes, preferredTimeZone } from './timezone'

describe('event helpers for the redesign', () => {
  it('sorts an event into live, upcoming or past', () => {
    const event = { starts_at: '2030-03-10T16:00:00Z', ends_at: '2030-03-10T22:00:00Z' }
    expect(eventPhase(event, Date.parse('2030-03-09T00:00:00Z'))).toBe('upcoming')
    expect(eventPhase(event, Date.parse('2030-03-10T17:00:00Z'))).toBe('live')
    expect(eventPhase(event, Date.parse('2030-03-11T00:00:00Z'))).toBe('past')
    // AI access is a separate line: opening it early for set-up doesn't start the event...
    const early = {
      ...event,
      window_opens_at: '2030-03-09T00:00:00Z',
      window_closes_at: '2030-03-10T21:00:00Z',
    }
    expect(eventPhase(early, Date.parse('2030-03-09T12:00:00Z'))).toBe('upcoming')
    // ...closing it early doesn't end it...
    const closed = {
      ...event,
      window_opens_at: event.starts_at,
      window_closes_at: '2030-03-10T17:00:00Z',
    }
    expect(eventPhase(closed, Date.parse('2030-03-10T18:00:00Z'))).toBe('live')
    // ...and extending it past the end keeps the event live until it closes.
    const extended = {
      ...event,
      window_opens_at: event.starts_at,
      window_closes_at: '2030-03-11T01:00:00Z',
    }
    expect(eventPhase(extended, Date.parse('2030-03-11T00:00:00Z'))).toBe('live')
    expect(eventPhase(extended, Date.parse('2030-03-11T01:00:00Z'))).toBe('past')
  })

  it('does not warn about capacity once AI access has closed (#33)', () => {
    const capacity: EventItem['capacity'] = {
      status: 'warning',
      source: 'settings',
      peak_factor: 2,
      overlapping_events: 0,
      checks: [],
    }
    expect(overCapacity({ capacity, status: 'open' })).toBe(true)
    expect(overCapacity({ capacity, status: 'ended' })).toBe(false)
  })

  it('says times in short, plain words', () => {
    expect(formatShortRange('2030-03-10T16:00:00Z', '2030-03-10T20:00:00Z', 'Asia/Beirut')).toBe(
      'Sun 10 Mar, 18:00 – 22:00',
    )
    expect(zoneLabel('America/New_York')).toBe('New York time')
    expect(zoneLabel('UTC')).toBe('UTC')
    const now = Date.parse('2030-03-01T00:00:00Z')
    expect(relativeTime('2030-03-18T00:00:00Z', now)).toBe('in 17 days')
    expect(relativeTime('2030-03-01T03:00:00Z', now)).toBe('in 3 hours')
  })

  it('starts a new event in the browser’s zone when the platform only says UTC', () => {
    expect(preferredTimeZone('UTC', 'Asia/Amman')).toBe('Asia/Amman')
    expect(preferredTimeZone('Asia/Beirut', 'Asia/Amman')).toBe('Asia/Beirut')
    expect(preferredTimeZone('UTC', null)).toBe('UTC')
    expect(addMinutes('2030-03-10T23:45', 30)).toBe('2030-03-11T00:15')
  })

  it('shows amounts with grouped digits and a unit, and reads only the digits', () => {
    function Field() {
      const [value, setValue] = useState(2_000_000)
      return (
        <>
          <label htmlFor="tokens">AI tokens</label>
          <AmountInput id="tokens" value={value} onValueChange={setValue} suffix="tokens" />
          <output>{Number.isNaN(value) ? 'empty' : String(value)}</output>
        </>
      )
    }
    render(<Field />)
    const input = screen.getByLabelText('AI tokens')
    expect(input).toHaveValue('2,000,000')
    expect(screen.getByText('tokens')).toHaveAttribute('aria-hidden', 'true')
    fireEvent.focus(input)
    expect(input).toHaveValue('2000000')
    fireEvent.change(input, { target: { value: '3,500x' } })
    expect(screen.getByRole('status')).toHaveTextContent('3500')
    fireEvent.change(input, { target: { value: '' } })
    expect(screen.getByRole('status')).toHaveTextContent('empty')
  })
})
