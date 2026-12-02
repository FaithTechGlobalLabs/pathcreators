import { useEffect, useState } from 'react'

import {
  EVENT_PHASE,
  eventPhase as sharedEventPhase,
  type EventTimes,
} from '../../lib/status-labels'

/**
 * Where an event is in its life, as a list groups it (and `?show=` names it): on now, still to
 * come, or over ("past" in the address; the words are the shared ones: Live, Upcoming, Ended).
 */
export type EventPhase = 'live' | 'upcoming' | 'past'

/**
 * The shared rule (lib/status-labels `eventPhase`): Upcoming before the start, Live until the
 * end or while AI access is extended past it, Ended after. AI access opening or closing early
 * never changes it. Kept live here as the clock moves.
 */
export function eventPhase(event: EventTimes, now = Date.now()): EventPhase {
  const phase = sharedEventPhase(event, now)
  return phase === 'ended' ? 'past' : phase
}

export const PHASE_LABELS: Record<EventPhase, string> = {
  live: EVENT_PHASE.live,
  upcoming: EVENT_PHASE.upcoming,
  past: EVENT_PHASE.ended,
}

/** "in 17 days", "in 3 hours", "tomorrow": how far off something is, in plain words. */
export function relativeTime(iso: string, now = Date.now()): string {
  const ms = Date.parse(iso) - now
  const future = ms >= 0
  const abs = Math.abs(ms)
  const minutes = Math.round(abs / 60_000)
  const hours = Math.round(abs / 3_600_000)
  const days = Math.round(abs / 86_400_000)
  let amount: string
  if (minutes < 1) return 'now'
  if (minutes < 60) amount = `${String(minutes)} ${minutes === 1 ? 'minute' : 'minutes'}`
  else if (hours < 48) amount = `${String(hours)} ${hours === 1 ? 'hour' : 'hours'}`
  else amount = `${String(days)} days`
  return future ? `in ${amount}` : `${amount} ago`
}

/** "Now" for a render, refreshed every minute (phases and countdowns move on their own). */
export function useNow(intervalMs = 60_000): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = setInterval(() => {
      setNow(Date.now())
    }, intervalMs)
    return () => {
      clearInterval(timer)
    }
  }, [intervalMs])
  return now
}
