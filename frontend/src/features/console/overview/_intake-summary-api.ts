import { useQuery } from '@tanstack/react-query'

import type { Schemas } from '../../../api/client'
import { ApiError } from '../../../app/auth/session'

/** Who is coming to one event: the organisers' intake summary (INT-04). */
export type IntakeSummary = Schemas['EventIntakeSummaryOut']
export type TeamSummary = Schemas['TeamIntakeSummaryOut']
export type Mix = Schemas['IntakeMix']
export type FlaggedMember = Schemas['FlaggedMember']
export type Flag = FlaggedMember['flags'][number]
export type Count = Schemas['IntakeCount']

export function intakeSummaryQueryKey(eventId: string) {
  return ['intake-summary', 'event', eventId] as const
}

/** GET as JSON; a refusal becomes an `ApiError` with the API's code and plain words. */
export async function getJson<T>(url: string): Promise<T> {
  const response = await fetch(url, {
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) {
    let code = `http_${String(response.status)}`
    let message = `Request failed with status ${String(response.status)}`
    try {
      const body = (await response.json()) as { detail?: { code?: string; message?: string } }
      code = body.detail?.code ?? code
      message = body.detail?.message ?? message
    } catch {
      // Not JSON: keep the status.
    }
    throw new ApiError(response.status, code, message, {})
  }
  return (await response.json()) as T
}

/** Refreshes every minute while open: intakes change as people fill them in. */
export function useIntakeSummary(eventId: string) {
  return useQuery({
    queryKey: intakeSummaryQueryKey(eventId),
    queryFn: () => getJson<IntakeSummary>(`/api/intake-summary/events/${eventId}`),
    refetchInterval: 60_000,
  })
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 403) {
      return "Only this event's managers can see who is coming. Ask a FaithTech admin if you think you should be one."
    }
    if (error.code === 'not_signed_in') return 'Your session has ended. Sign in again.'
    if (!error.code.startsWith('http_')) return error.message
  }
  return 'Something went wrong on our side. Try again in a minute.'
}

// --- words for the keys the API sends --------------------------------------------------------

export const FLAG_LABELS: Record<Flag, string> = {
  github_missing: 'No GitHub username',
  github_unverified: 'GitHub not confirmed',
  device_unsupported: 'Laptop not supported',
  device_unknown: 'Laptop may not work',
  intake_incomplete: 'Intake not finished',
}

export const FLAG_VARIANTS: Record<Flag, 'destructive' | 'warning' | 'info' | 'outline'> = {
  github_missing: 'destructive',
  github_unverified: 'warning',
  device_unsupported: 'warning',
  device_unknown: 'info',
  intake_incomplete: 'outline',
}

export const MISSING_LABELS: Record<string, string> = {
  skill_level: 'experience',
  roles: 'what they’d like to do',
  device_os: 'laptop',
  github_username: 'GitHub username',
}

export const SKILL_LABELS: Record<string, string> = {
  never_built: 'Never built an app',
  some_experience: 'Built a little',
  experienced: 'Builds often',
  not_answered: 'Not answered yet',
}

export const ROLE_LABELS: Record<string, string> = {
  design: 'Design',
  front_end: 'Front end',
  back_end: 'Back end',
  content: 'Content',
  other: 'Something else',
}

export const DEVICE_LABELS: Record<string, string> = {
  macos: 'Mac',
  windows: 'Windows',
  linux: 'Linux',
  chromeos: 'Chromebook',
  tablet: 'Tablet',
  none: 'No laptop',
  unknown: 'Not sure',
  not_answered: 'Not answered yet',
}

export const SUPPORT_LABELS: Record<string, string> = {
  supported: 'Supported',
  unsupported: 'Not supported',
  unknown: 'Can’t promise',
  not_answered: 'Not answered yet',
}

export const TEAM_STATUS_LABELS: Record<string, string> = {
  pending: 'Waiting for approval',
  approved: 'Approved',
  rejected: 'Not approved',
}

export function label(labels: Record<string, string>, key: string): string {
  return labels[key] ?? key
}

/** "Wed 10 Mar, 18:00" in the event's time zone. */
export function formatWhen(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat('en-GB', {
    timeZone,
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  }).format(new Date(iso))
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${String(n)} ${n === 1 ? one : many}`
}
