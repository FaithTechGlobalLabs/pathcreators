import { useQuery, type QueryClient } from '@tanstack/react-query'

import type { Schemas } from '../../api/client'
import { ApiError, fieldMessages, sendJson } from '../../app/auth/session'
import { HOME_QUERY_KEY } from '../home/api'
import { MY_TEAMS_QUERY_KEY } from '../teams/api'

/** Your own intake on a team, as the API returns it. */
export type MyIntake = Schemas['MyIntakeOut']
export type Answers = Schemas['AnswersOut']
export type IntakePatch = Schemas['IntakePatch']
export type DeviceOption = Schemas['DeviceOptionOut']
export type Devices = Schemas['DevicesOut']
export type TeamIntakes = Schemas['TeamIntakesOut']
export type MemberIntake = Schemas['MemberIntakeOut']
export type Project = Schemas['ProjectOut']
export type GitHubAccount = Schemas['GitHubAccountOut']
export type SkillLevel = Schemas['SkillLevel']
export type IntakeRole = Schemas['IntakeRole']
export type IntakeStatus = Schemas['IntakeStatus']

export const DEVICES_QUERY_KEY = ['intake', 'devices'] as const

export function myIntakeQueryKey(teamId: string) {
  return ['intake', teamId, 'me'] as const
}

export function teamIntakesQueryKey(teamId: string) {
  return ['intake', teamId, 'members'] as const
}

export function projectQueryKey(teamId: string) {
  return ['intake', teamId, 'project'] as const
}

const quiet = { updateSession: false } as const

function teamUrl(teamId: string, rest: string): string {
  return `/api/intake/teams/${encodeURIComponent(teamId)}${rest}`
}

async function getJson<T>(url: string): Promise<T> {
  const response = await fetch(url, {
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) {
    let code = `http_${String(response.status)}`
    let message = `Request failed with status ${String(response.status)}`
    let fields: Record<string, string> = {}
    try {
      const body = (await response.json()) as {
        detail?: { code?: string; message?: string; fields?: unknown }
      }
      code = body.detail?.code ?? code
      message = body.detail?.message ?? message
      fields = fieldMessages(body.detail?.fields)
    } catch {
      // Not JSON: keep the status.
    }
    throw new ApiError(response.status, code, message, fields)
  }
  return (await response.json()) as T
}

const noRetryOn4xx = (count: number, error: unknown) =>
  !(error instanceof ApiError && error.status < 500) && count < 1

/** The device matrix (D-12). It is configuration, so it rarely changes: read it once. */
export function useDevices() {
  return useQuery({
    queryKey: DEVICES_QUERY_KEY,
    queryFn: () => getJson<Devices>('/api/intake/devices'),
    staleTime: 10 * 60_000,
  })
}

/** Your intake on this team (you must be on it). */
export function useMyIntake(teamId: string, enabled = true) {
  return useQuery({
    queryKey: myIntakeQueryKey(teamId),
    queryFn: () => getJson<MyIntake>(teamUrl(teamId, '/me')),
    enabled: enabled && teamId !== '',
    retry: noRetryOn4xx,
  })
}

/** Every member's intake (leader and event managers only). */
export function useTeamIntakes(teamId: string, enabled: boolean) {
  return useQuery({
    queryKey: teamIntakesQueryKey(teamId),
    queryFn: () => getJson<TeamIntakes>(teamUrl(teamId, '/members')),
    enabled: enabled && teamId !== '',
    retry: noRetryOn4xx,
  })
}

/** The team's project summary. */
export function useProject(teamId: string, enabled = true) {
  return useQuery({
    queryKey: projectQueryKey(teamId),
    queryFn: () => getJson<Project>(teamUrl(teamId, '/project')),
    enabled: enabled && teamId !== '',
    retry: noRetryOn4xx,
  })
}

/** Save some answers. Only the fields in `patch` change (save-as-you-go). */
export async function saveIntake(client: QueryClient, teamId: string, patch: IntakePatch) {
  const saved = await sendJson<MyIntake>(client, 'PATCH', teamUrl(teamId, '/me'), patch, quiet)
  client.setQueryData(myIntakeQueryKey(teamId), saved)
  void client.invalidateQueries({ queryKey: teamIntakesQueryKey(teamId) })
  // "Step N of M" and the next step on home and Your teams come from the same answers.
  void client.invalidateQueries({ queryKey: MY_TEAMS_QUERY_KEY })
  void client.invalidateQueries({ queryKey: HOME_QUERY_KEY })
  return saved
}

/** Set the project summary (leader). An empty summary removes it. */
export async function saveProject(client: QueryClient, teamId: string, summary: string) {
  const saved = await sendJson<Project>(
    client,
    'PUT',
    teamUrl(teamId, '/project'),
    { summary },
    quiet,
  )
  client.setQueryData(projectQueryKey(teamId), saved)
  return saved
}

/** Codes whose API message already says what happened and what to do (voice guide §4). */
const API_WORDS = new Set([
  'intake_closed',
  'unknown_device',
  'needs_too_long',
  'summary_too_long',
  'github_username_invalid',
  'github_username_not_found',
  'github_account_taken',
  'github_account_changed',
  'forbidden',
  'not_found',
])

const MESSAGES: Record<string, string> = {
  not_signed_in: 'Your session has ended. Sign in again, then try once more.',
  csrf_failed: 'This page is out of date. Reload it, then try again.',
}

export const CATCH_ALL = "This didn't work, and it's on our side. Try again in a minute."

/** Plain words for whatever went wrong. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (API_WORDS.has(error.code)) return error.message
    return MESSAGES[error.code] ?? CATCH_ALL
  }
  return "We couldn't reach PathCreators. Check your internet connection, then try again."
}
