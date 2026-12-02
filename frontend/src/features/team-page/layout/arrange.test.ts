import { describe, expect, it } from 'vitest'

import { DANIEL, makeTeam, memberView } from '../../teams/testing'
import { teamPageSections, type TeamPageSection } from '../registry'
import { arrangeTabs, roleOf } from './arrange'

const Stub = () => null
const s = (id: string, extra: Partial<TeamPageSection> = {}): TeamPageSection => ({
  id,
  title: id,
  order: 10,
  tab: 'overview',
  Component: Stub,
  ...extra,
})

const leader = makeTeam({ status: 'approved' })
const participant = memberView({ status: 'approved' })
const builder = makeTeam({
  status: 'approved',
  my_user_id: DANIEL.user_id,
  my_role: 'member',
  permissions: { manage: false, edit_own_flag: true, leave: true, changes_open: true },
})

function ids(team: Parameters<typeof arrangeTabs>[1]) {
  return arrangeTabs(teamPageSections, team).map((t) => [t.tab, t.sections.map((x) => x.id)])
}

describe('arranging the team page for a role', () => {
  it('works out the role: leader (also for event managers), builder, participant', () => {
    expect(roleOf(leader)).toBe('leader')
    expect(roleOf(makeTeam({ my_role: 'viewer', my_user_id: 'someone-else' }))).toBe('leader')
    expect(roleOf(builder)).toBe('builder')
    expect(roleOf(participant)).toBe('participant')
  })

  it('orders tabs per role, sorts within a tab with per-role overrides, drops empty tabs', () => {
    const sections = [
      s('board', { tab: 'ideas' }),
      s('code', { tab: 'build', order: 20 }),
      s('repo', { tab: 'build', order: 30, orderFor: { leader: 5 } }),
      s('list', { tab: 'overview', order: 0 }),
      s('help', { tab: 'help' }),
      s('hidden', { tab: 'team', visible: () => false }),
    ]
    const shape = (team: typeof leader) =>
      arrangeTabs(sections, team).map((t) => `${t.tab}:${t.sections.map((x) => x.id).join(',')}`)
    expect(shape(leader)).toEqual(['overview:list', 'build:repo,code', 'ideas:board', 'help:help'])
    expect(shape(builder)).toEqual(['overview:list', 'build:code,repo', 'ideas:board', 'help:help'])
    expect(shape(participant)).toEqual([
      'overview:list',
      'ideas:board',
      'build:code,repo',
      'help:help',
    ])
    // The Overview is there even with no section in it (it holds the next step and status).
    expect(arrangeTabs([s('x', { tab: 'help' })], leader).map((t) => t.tab)).toEqual([
      'overview',
      'help',
    ])
  })

  it('the real sections: everyone starts on the Overview with the checklist and the guide', () => {
    for (const team of [leader, builder, participant]) {
      expect(ids(team)[0]).toEqual(['overview', ['readiness', 'quick-start']])
    }
    // The leader gets the team ready, then creates the repository first in "Build".
    expect(ids(leader).map(([t]) => t)).toEqual([
      'overview',
      'team',
      'build',
      'ideas',
      'help',
      'settings',
    ])
    expect(ids(leader)[1]).toEqual(['team', ['members', 'intake', 'approval']])
    expect(ids(leader)[2]).toEqual([
      'build',
      ['repository', 'deployments', 'app-logs', 'ai-access', 'ai-budget', 'hosting'],
    ])
    // A builder goes straight to Creator and the code.
    expect(ids(builder)[1]).toEqual([
      'build',
      [
        'install-claude',
        'builder-repo',
        'deployments',
        'app-logs',
        'repository',
        'ai-access',
        'ai-budget',
        'hosting',
      ],
    ])
    // A participant goes to ideas and design, and never sees builder-only sections.
    expect(ids(participant)[1]).toEqual(['ideas', ['miro-board', 'inspiration']])
    const flat = ids(participant).flatMap(([, list]) => list)
    expect(flat).not.toContain('install-claude')
    expect(flat).not.toContain('builder-repo')
    expect(flat).not.toContain('withdraw')
    expect(ids(participant).map(([t]) => t)).not.toContain('settings')
  })

  it('every section has whole-sentence link words', () => {
    expect(
      teamPageSections.filter((x) => !x.linkLabel?.startsWith('Go to ')).map((x) => x.id),
    ).toEqual([])
  })
})
