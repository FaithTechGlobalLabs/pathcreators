import { useEffect, useState } from 'react'

import type { EventItem } from './api'

/** Where an event is in its life, as people think of it: on now, still to come, or over. */
export type EventPhase = 'live' | 'upcoming' | 'past'

interface Timed {
  starts_at: string
  ends_at: string
  status?: EventItem['status']
}

/**
 * Live from its start (or once AI access opens early for set-up) until its end; past after it.
 * The API adds its own `phase` to some answers (X-10); this is the same rule, worked out here.
 */
export function eventPhase(event: Timed, now = Date.now()): EventPhase {
  if (now >= Date.parse(event.ends_at)) return 'past'
  if (now >= Date.parse(event.starts_at) || event.status === 'open') return 'live'
  return 'upcoming'
}

export const PHASE_LABELS: Record<EventPhase, string> = {
  live: 'Live',
  upcoming: 'Upcoming',
  past: 'Past',
}

/**
 * The team numbers the API adds to an event (X-10, `EventOut.counts`).
 * TODO(api): once ux/backend-apis is merged, `EventItem` has `counts` and this reads it directly.
 */
export interface EventCounts {
  teams: { approved: number; pending: number; rejected: number; withdrawn: number }
  members: number
  builders: number
}

export function eventCounts(event: EventItem): EventCounts | null {
  const counts = (event as EventItem & { counts?: EventCounts | null }).counts
  return counts ?? null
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
