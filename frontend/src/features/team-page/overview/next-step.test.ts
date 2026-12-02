import { describe, expect, it } from 'vitest'

import type { Readiness } from '../../readiness/api'
import { makeTeam, memberView } from '../../teams/testing'
import type { TeamAIUsage, TeamDeployments } from '../sections/_status-api'
import { decideNextStep } from './next-step'

const team = makeTeam({ status: 'approved' })

const allDone: Readiness = {
  team_id: 'team-1',
  role: 'builder',
  is_leader: true,
  environment: 'ready',
  items: [
    { key: 'intake', status: 'done', reason: 'complete' },
    { key: 'deploy', status: 'done', reason: 'live' },
  ],
  next_step: null,
  done: 2,
  total: 2,
}

const deploy = {
  id: 'd-2',
  commit_sha: 'c8d7f0a0',
  short_sha: 'c8d7f0a',
  status: 'failed' as const,
  started_at: '2030-03-10T18:00:00Z',
  finished_at: null,
  log_url: 'https://github.com/x/y/actions/runs/1',
  message: null,
  actor: null,
}

const failed: TeamDeployments = {
  team_id: 'team-1',
  app_url: 'https://lamplight.apps.example.org',
  state: 'failed',
  latest: deploy,
  live: { ...deploy, id: 'd-1', short_sha: 'f948ef9', status: 'succeeded' },
  recent: [],
}

const usage = (status: TeamAIUsage['status']): TeamAIUsage => ({
  team_id: 'team-1',
  team_name: 'Lamplight',
  event_id: 'ev-1',
  status,
  percent_used: 95,
  limiting: 'tokens',
  budget_percent_used: 17,
  used_usd: 8.84,
  budget_usd: 50.94,
  spend_cap_usd: 60,
  tokens_used: 1_900_000,
  tokens_limit: 2_000_000,
  requests_used: 140,
  requests_limit: 1500,
  rate_per_minute: 120,
  max_concurrent: 12,
  last_used_at: null,
  message: 'Your team has used 95% of its AI tokens.',
})

describe('the one next step (audit T-01)', () => {
  it('a failed deploy beats a finished checklist and a nearly spent budget', () => {
    const step = decideNextStep({
      team,
      role: 'builder',
      readiness: allDone,
      deploys: failed,
      usage: usage('near_limit'),
    })
    expect(step).toMatchObject({ kind: 'deploy_failed', tone: 'danger' })
    expect(step?.text).toContain('c8d7f0a failed')
    expect(step?.text).toContain('still shows commit f948ef9')
    expect(step?.action).toEqual({ section: 'app-logs', label: 'See what went wrong' })
  })

  it('a participant is told the builders can fix it, and sent to the app', () => {
    const step = decideNextStep({ team, role: 'participant', readiness: allDone, deploys: failed })
    expect(step?.text).toContain('Your builders can fix it.')
    expect(step?.action?.section).toBe('deployments')
  })

  it('then the AI budget: paused, then close', () => {
    expect(
      decideNextStep({ team, role: 'builder', readiness: allDone, usage: usage('reached') }),
    ).toMatchObject({ kind: 'ai_reached', tone: 'danger' })
    expect(
      decideNextStep({ team, role: 'builder', readiness: allDone, usage: usage('near_limit') }),
    ).toMatchObject({ kind: 'ai_near_limit', tone: 'warning' })
  })

  it('then the checklist’s next step, in its own words', () => {
    const readiness: Readiness = {
      ...allDone,
      items: [{ key: 'repository', status: 'todo', reason: 'can_create' }],
      next_step: 'repository',
      done: 0,
      total: 1,
    }
    expect(decideNextStep({ team, role: 'leader', readiness })).toMatchObject({
      kind: 'checklist:repository',
      tone: 'action',
      action: { section: 'repository', label: 'Create your repository' },
    })
  })

  it('all done: "You’re all set" only says the app is live when it is', () => {
    const live = decideNextStep({
      team,
      role: 'builder',
      readiness: allDone,
      deploys: { ...failed, state: 'live' },
    })
    expect(live).toMatchObject({ kind: 'all_done', tone: 'success' })
    expect(live?.text).toContain('Your app is live')
    const unknown = decideNextStep({ team, role: 'builder', readiness: allDone })
    expect(unknown?.text).not.toContain('Your app is live')
  })

  it('an ended event, a rejected or withdrawn team, an event manager, and loading', () => {
    expect(
      decideNextStep({
        team,
        role: 'builder',
        readiness: { ...allDone, environment: 'closed' },
        deploys: failed,
      }),
    ).toMatchObject({ kind: 'ended' })
    expect(
      decideNextStep({ team: makeTeam({ status: 'rejected' }), role: 'leader' }),
    ).toMatchObject({ kind: 'rejected', tone: 'danger' })
    expect(decideNextStep({ team: makeTeam({ status: 'withdrawn' }), role: 'leader' })).toBeNull()
    expect(
      decideNextStep({ team: makeTeam({ my_role: 'viewer', status: 'approved' }), role: 'leader' }),
    ).toBeNull()
    expect(decideNextStep({ team: memberView(), role: 'participant' })).toBeUndefined()
  })
})

describe('next steps that open a page or wait for approval (#11, #12)', () => {
  const waiting = (
    key: 'intake' | 'github',
    reason: Readiness['items'][number]['reason'],
  ): Readiness => ({
    ...allDone,
    items: [{ key, status: 'todo', reason }],
    next_step: key,
    done: 0,
    total: 1,
  })

  it('opens the intake wizard itself, not the section that links to it', () => {
    const step = decideNextStep({
      team,
      role: 'participant',
      readiness: waiting('intake', 'not_started'),
    })
    expect(step?.action).toMatchObject({
      label: 'Start your intake',
      path: '/teams/team-1/intake',
    })
  })

  it('opens the GitHub step of the intake for a missing username', () => {
    const step = decideNextStep({ team, role: 'builder', readiness: waiting('github', 'missing') })
    expect(step?.action?.path).toBe('/teams/team-1/intake?step=github')
  })

  it('a pending team with nothing to do is not sent to a board it doesn’t have yet', () => {
    const quiet: Readiness = { ...allDone, items: [], next_step: null, done: 0, total: 0 }
    const pending = decideNextStep({ team: makeTeam(), role: 'participant', readiness: quiet })
    expect(pending?.text).not.toMatch(/sketch your idea/)
    expect(pending?.text).toMatch(/once an event manager approves your team/)
    expect(pending?.action?.section).toBe('approval')
    const approved = decideNextStep({ team, role: 'participant', readiness: quiet })
    expect(approved?.action?.section).toBe('miro-board')
  })
})
