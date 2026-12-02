import type { Readiness } from '../../readiness/api'
import { CHECKLIST_COPY, ENVIRONMENT_LABELS, ITEMS, sentenceFor } from '../../readiness/copy'
import type { Team } from '../../teams/api'
import type { TeamPageRole } from '../registry'
import type { TeamAIUsage, TeamDeployments, TeamWindow } from '../sections/_status-api'

export type NextStepTone = 'danger' | 'warning' | 'action' | 'success' | 'neutral'

export interface NextStep {
  /** What decided it, for tests and analytics: "deploy_failed", "checklist:intake"… */
  kind: string
  tone: NextStepTone
  title: string
  text: string
  /**
   * The one thing to do: a section of the page to go to, with the link's words, or a page
   * (`path`) when the section would only be one more click away (the intake wizard, #11).
   */
  action?: { label?: string; section: string; path?: string }
}

export interface NextStepInput {
  team: Team
  role: TeamPageRole
  readiness?: Readiness
  deploys?: TeamDeployments
  usage?: TeamAIUsage
  window?: TeamWindow
}

/**
 * The ONE next step for this person, from what the page knows now (audit T-01). The order is
 * what matters most: an ended event, a team that wasn't approved, a deploy that failed and the
 * AI budget come before the checklist, so a finished checklist never hides a broken app.
 * `undefined` while the checklist is still loading (show a placeholder), `null` when there is
 * nothing to show (an event manager looking in).
 */
export function decideNextStep({
  team,
  role,
  readiness,
  deploys,
  usage,
  window,
}: NextStepInput): NextStep | null | undefined {
  if (team.status === 'withdrawn') return null
  const viewer = team.my_role === 'viewer'

  if (team.status === 'rejected') {
    return {
      kind: 'rejected',
      tone: 'danger',
      title: 'Your event manager didn’t approve this team.',
      text:
        team.decision_reason ??
        'Your team stays registered. If you can fix this, do, then ask your event manager to look at it again.',
      action: { section: 'approval', label: 'See your team’s approval' },
    }
  }

  const ended = window?.state === 'closed' || readiness?.environment === 'closed'
  if (ended) {
    return {
      kind: 'ended',
      tone: 'neutral',
      title: 'The event has ended.',
      text: 'Your code is safe in your team’s repository and on your laptop. See what happens to your app and its data next.',
      action: { section: 'hosting', label: 'See what happens after the event' },
    }
  }

  const builds = role !== 'participant'
  if (deploys?.state === 'failed' && deploys.latest) {
    const { latest, live } = deploys
    const what = latest.status === 'stalled' ? 'stopped without finishing' : 'failed'
    const still = live
      ? ` Your app still shows commit ${live.short_sha}, the last one that worked.`
      : ''
    return {
      kind: 'deploy_failed',
      tone: 'danger',
      title: 'Your latest change didn’t go live.',
      text: builds
        ? `The deploy of commit ${latest.short_sha} ${what}.${still} Open the log to see which step went wrong; you can paste its error into Claude and ask for help.`
        : `The deploy of commit ${latest.short_sha} ${what}.${still} Your builders can fix it.`,
      action: builds
        ? { section: 'app-logs', label: 'See what went wrong' }
        : { section: 'deployments', label: 'Go to your app' },
    }
  }

  if (usage?.status === 'reached') {
    return {
      kind: 'ai_reached',
      tone: 'danger',
      title: 'AI is paused for your team.',
      text: `${usage.message} Your code is safe in your team repo.`,
      action: { section: 'ai-budget', label: 'See your AI budget' },
    }
  }
  if (usage?.status === 'near_limit') {
    return {
      kind: 'ai_near_limit',
      tone: 'warning',
      title: 'Your team is close to its AI budget.',
      text: usage.message,
      action: { section: 'ai-budget', label: 'See your AI budget' },
    }
  }

  if (viewer) return null
  if (!readiness) return undefined

  const who = { isLeader: readiness.is_leader, isBuilder: readiness.role === 'builder' }
  const next = readiness.items.find((i) => i.key === readiness.next_step)
  if (next) {
    const said = sentenceFor(next.key, next.reason, who)
    // Intake answers are given in the wizard: open it, not the section that links to it.
    const wizard =
      next.key === 'intake'
        ? `/teams/${team.id}/intake`
        : next.key === 'github' && said.section === 'intake'
          ? `/teams/${team.id}/intake?step=github`
          : undefined
    return {
      kind: `checklist:${next.key}`,
      tone: next.status === 'problem' ? 'warning' : 'action',
      title: ITEMS[next.key].title,
      text: said.text,
      action: { section: said.section, label: said.action, ...(wizard ? { path: wizard } : {}) },
    }
  }
  if (readiness.environment === 'problem') {
    return {
      kind: 'environment_problem',
      tone: 'warning',
      title: 'Your team’s hosting space needs attention.',
      text: ENVIRONMENT_LABELS.problem,
      action: { section: 'get-help', label: 'Get help' },
    }
  }
  if (readiness.done === readiness.total && readiness.total > 0) {
    const live = deploys?.state === 'live'
    return {
      kind: 'all_done',
      tone: 'success',
      title: CHECKLIST_COPY.allDone,
      text: live
        ? CHECKLIST_COPY.allDoneBody
        : 'Everything on your checklist is done. Take a moment: who will this help?',
      action: live ? { section: 'deployments', label: 'Go to your app' } : undefined,
    }
  }
  // The team board only exists once the team is approved (#12).
  if (team.status !== 'approved') {
    return {
      kind: 'nothing',
      tone: 'neutral',
      title: CHECKLIST_COPY.nothingToDo,
      text: 'Your checklist updates by itself as things happen. Your team board and the rest of the tools open once an event manager approves your team.',
      action: { section: 'approval', label: 'See your team’s approval' },
    }
  }
  return {
    kind: 'nothing',
    tone: 'neutral',
    title: CHECKLIST_COPY.nothingToDo,
    text: 'Your checklist updates by itself as things happen. Meanwhile, sketch your idea on the team board.',
    action: { section: 'miro-board', label: 'Go to your team board' },
  }
}
