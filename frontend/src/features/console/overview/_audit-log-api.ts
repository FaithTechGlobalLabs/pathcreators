import { keepPreviousData, useQuery } from '@tanstack/react-query'

import type { Schemas } from '../../../api/client'
import { ApiError } from '../../../app/auth/session'
import { humanText } from '../../../lib/audit-format'
import { formatAllowance } from '../../../lib/money'
import { getJson } from './_intake-summary-api'

/**
 * The audit log viewer (E12.S2, OPS-03, NFR-12): `GET /api/console-actions/audit`. Managers see
 * their events' entries, admins everything; the API decides. Entries show what the audit log
 * stores (no secrets, no email addresses), plus display names.
 */
export type AuditEntry = Schemas['ConsoleAuditEntryOut']
export type AuditPage = Schemas['ConsoleAuditPageOut']
export type AuditActor = Schemas['ConsoleAuditActorOut']
export type AuditFacets = Schemas['AuditFacetsOut']

export interface AuditQuery {
  event_id?: string
  team_id?: string
  actor?: string
  action?: string
  since?: string
  until?: string
  before?: number
  limit?: number
}

export const PAGE_SIZE = 25

function search(query: AuditQuery): string {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== '') params.set(key, String(value))
  }
  const text = params.toString()
  return text ? `?${text}` : ''
}

export function auditQueryKey(query: AuditQuery) {
  return ['console-audit', 'page', query] as const
}

export function useAuditPage(query: AuditQuery, enabled = true) {
  return useQuery({
    queryKey: auditQueryKey(query),
    queryFn: () => getJson<AuditPage>(`/api/console-actions/audit${search(query)}`),
    enabled,
    placeholderData: keepPreviousData,
    refetchInterval: 30_000,
  })
}

/** Which entries the reader sees, for the event filter's "all" option (the API decides). */
export const SCOPE_LABELS: Record<AuditFacets['scope'], string> = {
  everything: 'Every event, and platform-wide changes',
  every_event: 'Every event',
  some_events: 'Every event you manage',
}

export function useAuditFacets(eventId: string) {
  return useQuery({
    queryKey: ['console-audit', 'facets', eventId || 'all'] as const,
    queryFn: () =>
      getJson<AuditFacets>(`/api/console-actions/audit/facets${search({ event_id: eventId })}`),
  })
}

export function auditErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 403) {
      return "Only this event's managers and FaithTech admins can read its audit log."
    }
    if (error.code === 'not_signed_in') return 'Your session has ended. Sign in again.'
    if (!error.code.startsWith('http_')) return error.message
  }
  return 'Something went wrong on our side. Try again in a minute.'
}

// --- words ----------------------------------------------------------------------------------

/** What each action means, in plain words. Unknown actions show as they are stored. */
export const ACTION_LABELS: Record<string, string> = {
  'event.created': 'Created the event',
  'event.updated': 'Changed the event',
  'event.window_closed_early': 'Closed AI access early',
  'event.window_extended': 'Kept AI access open longer',
  'role.granted': 'Gave a role',
  'role.revoked': 'Took a role away',
  'team.registered': 'Registered a team',
  'team.approved': 'Approved the team',
  'team.rejected': 'Rejected the team',
  'team.withdrawn': 'Withdrew the team',
  'team.invite_sent': 'Invited someone to the team',
  'team.invite_revoked': 'Cancelled an invitation',
  'team.join_link_created': 'Made a join link',
  'team.member_joined': 'Joined the team',
  'team.member_left': 'Left the team',
  'team.member_removed': 'Removed a member',
  'team.member_updated': 'Changed a member',
  'team.leader_transferred': 'Handed over leadership',
  'team.project_summary_updated': 'Changed the project summary',
  'team.ai_suspended': "Paused the team's AI access",
  'team.ai_restored': "Restored the team's AI access",
  'builder.ai_suspended': "Paused a builder's AI access",
  'builder.ai_restored': "Restored a builder's AI access",
  'quota.changed': 'Changed the AI quota',
  'team_environment.provisioning_requested': 'Started setup',
  'team_environment.retry_requested': 'Retried setup',
  'team_environment.reprovision_requested': 'Re-ran a setup part',
  'team_environment.part_requested': 'Asked for a setup part',
  'team_environment.removal_requested': "Asked to remove the team's space",
  'team_environment.database_maintenance_requested': 'Asked for database maintenance',
  'team_repository.requested': 'Asked for the repository',
  'team_repository.created': 'Created the repository',
  'team_repository.invite_resent': 'Resent a GitHub invitation',
  'team_repository.member_removed': 'Removed someone from the repository',
  'help_request.created': 'Asked for help',
  'help_request.assigned': 'Took a help request',
  'help_request.unassigned': 'Unassigned a help request',
  'help_request.status_changed': 'Moved a help request on',
  'help_request.note_updated': 'Wrote a note on a help request',
  'team.join_link_revoked': 'Turned off a join link',
  'team.builder_changed': 'Changed who builds',
  'team_repository.member_invited': 'Invited someone to the repository',
  'team_repository.invite_accepted': 'Accepted the GitHub invitation',
  'team_repository.adopted': 'Adopted an existing repository',
  'team_repository.deploy_credential_rotated': "Rotated the repository's deploy key",
  'team_environment.provisioned': "Finished setting up the team's space",
  'team_environment.failed': "Couldn't set up the team's space",
  'team_environment.removed': "Removed the team's space",
  'team_close.transfer_requested': 'Asked to move the repository to the leader',
  'team_close.transfer_cancelled': 'Cancelled moving the repository',
  'team_close.step_retry_requested': 'Retried a close-out step',
  'team_close.database_downloaded': 'Downloaded the database copy',
  'event.close_reminder_sent': 'Sent the closing reminder',
  'alert.fired': 'Raised an alert',
  'alert.cleared': 'Cleared an alert',
  'alert.webhook_set': 'Set the chat alerts webhook',
  'alert.webhook_removed': 'Removed the chat alerts webhook',
  'creator_sign_in.approved': 'Approved a Creator sign-in',
  'creator_sign_in.denied': 'Refused a Creator sign-in',
  'invite.created': 'Made an invite link',
  'invite.revoked': 'Revoked an invite link',
  'invite.used': 'Set up an account with an invite link',
  'credential.created': 'Added a key',
  'credential.rotated': 'Rotated a key',
  'credential.retired': 'Retired a key',
  'credential.restored': 'Restored a key',
  'upstream.registered': 'Added an AI upstream',
  'upstream.updated': 'Changed an AI upstream',
  'upstream.enabled': 'Enabled an AI upstream',
  'upstream.disabled': 'Disabled an AI upstream',
  'upstream.removed': 'Removed an AI upstream',
  'upstream.capability_tested': 'Tested an AI upstream',
  'routing.policy_created': "Set the event's AI routing",
  'routing.policy_changed': "Changed the event's AI routing",
  'routing.policy_removed': "Removed the event's AI routing",
  'pricing.price_added': 'Added a model price',
  'pricing.price_withdrawn': 'Withdrew a model price',
  'spend.price_set': 'Set a hosting price',
  'privacy.retention_applied': 'Deleted old data on schedule',
  'intake.reminder_sent': 'Sent an intake reminder',
  'builder_token.issued': 'Signed in with Creator',
  'builder_token.revoked': 'Signed out of Creator',
  'account.deleted': 'Deleted an account',
  'account.exported': 'Exported their data',
  'audit.pseudonymised': 'Pseudonymised a deleted account',
}

/** Nouns for the part before the dot, for actions with no words of their own yet. */
const SUBJECTS: Record<string, string> = {
  help_request: 'help request',
  team: 'team',
  team_repository: 'repository',
  team_environment: "team's space",
  team_close: 'close-out',
  event: 'event',
  role: 'role',
  quota: 'AI quota',
  alert: 'alert',
  invite: 'invite link',
  credential: 'key',
  upstream: 'AI upstream',
  routing: 'AI routing',
  pricing: 'price',
  account: 'account',
  builder_token: 'Creator sign-in',
}

/**
 * What each action means, in plain words (C-07): never the stored key. An action with no
 * words yet reads from its key: `help_request.reopened` → "Reopened (help request)".
 */
export function actionLabel(action: string): string {
  const known = ACTION_LABELS[action]
  if (known) return known
  const [subject = '', verb = action] = action.includes('.') ? action.split('.', 2) : ['', action]
  const words = verb.replace(/_/g, ' ')
  const sentence = words.charAt(0).toUpperCase() + words.slice(1)
  const noun = SUBJECTS[subject] ?? subject.replace(/_/g, ' ')
  return noun ? `${sentence} (${noun})` : sentence
}

const KEY_LABELS: Record<string, string> = {
  budget_usd: 'Budget',
  tokens: 'Tokens',
  requests: 'Requests',
  rate_per_minute: 'Requests per minute',
  burst: 'Burst',
  max_concurrent: 'Requests at once',
  reason: 'Reason',
  reason_given: 'Reason given',
  name: 'Name',
  on_behalf: "On the team's behalf",
  previous_status: 'Before',
  part: 'Part',
  user_id: 'Person',
  member_user_ids: 'Members',
  invite_ids: 'Invites',
  role: 'Role',
}

function words(key: string): string {
  const label = KEY_LABELS[key]
  if (label) return label
  // "invite_ids" lists ids nobody reads: it is shown as how many ("Invites 2").
  const text = key.replace(/_ids$/, 's').replace(/_/g, ' ')
  return text.charAt(0).toUpperCase() + text.slice(1)
}

export type AuditPeople = AuditEntry['people']

/**
 * One stored value in plain words (#37, #44): people by name, times in the zone, codes as
 * words. `null`: nothing worth showing (an id nobody can read).
 */
function show(key: string, value: unknown, people: AuditPeople, zone?: string): string | null {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'boolean') return value ? 'yes' : 'no'
  if (typeof value === 'number' && key === 'budget_usd') return formatAllowance(value)
  if (typeof value === 'number') return value.toLocaleString('en-US')
  // A user id the API named for us (person keys only, resolved on the server).
  if (typeof value === 'string') {
    if (key === 'name' || key.endsWith('_name')) return value
    return people[value]?.name ?? humanText(value, zone)
  }
  if (Array.isArray(value)) {
    const shown = value.map((v) => show(key, v, people, zone))
    const named = shown.filter((v): v is string => v !== null)
    // Ids nobody can read: say how many.
    if (named.length === 0) return value.length === 0 ? '—' : value.length.toLocaleString('en-US')
    return named.join(', ')
  }
  if (isRecord(value)) {
    // A change stored as {from, to} reads "no → yes"; anything else as "Key value, …" (C-07).
    if ('from' in value && 'to' in value) {
      return `${show(key, value.from, people, zone) ?? '—'} → ${show(key, value.to, people, zone) ?? '—'}`
    }
    return Object.entries(value)
      .flatMap(([k, v]) => {
        const shown = show(k, v, people, zone)
        return shown === null ? [] : [`${words(k)} ${shown}`]
      })
      .join(', ')
  }
  return typeof value === 'bigint' ? value.toString() : '—'
}

export interface DetailItem {
  label: string
  value: string
}

/**
 * The details as label/value pairs, as stored. A change (`before` and `after`, as in
 * `quota.changed`) reads "from → to" per field; anything nested reads as "Key value, …".
 * Times are shown in `timeZone` (the event's, or the browser's), named.
 */
export function detailItems(
  details: Record<string, unknown>,
  people: AuditPeople = {},
  timeZone?: string,
): DetailItem[] {
  const { before, after, ...rest } = details
  const items: DetailItem[] = []
  if (isRecord(after)) {
    const was = isRecord(before) ? before : {}
    for (const [key, value] of Object.entries(after)) {
      const to = show(key, value, people, timeZone)
      if (to === null) continue
      const from = key in was ? `${show(key, was[key], people, timeZone) ?? '—'} → ` : ''
      items.push({ label: words(key), value: `${from}${to}` })
    }
  } else if (before !== undefined) {
    rest.before = before
  }
  for (const [key, value] of Object.entries(rest)) {
    const shown = show(key, value, people, timeZone)
    if (shown !== null) items.push({ label: words(key), value: shown })
  }
  return items
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

/** Who acted, as people should read it: deleted accounts read "Deleted account". */
export function actorName(actor: AuditActor): string {
  if (actor.deleted) return 'Deleted account'
  if (actor.type === 'system') return `PathCreators (${actor.name})`
  return actor.name
}
