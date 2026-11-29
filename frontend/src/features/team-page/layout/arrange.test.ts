import { describe, expect, it } from 'vitest'

import { DANIEL, makeTeam, memberView } from '../../teams/testing'
import { teamPageSections, type TeamPageSection } from '../registry'
import { arrangeSections, roleOf } from './arrange'

const Stub = () => null
const s = (id: string, extra: Partial<TeamPageSection> = {}): TeamPageSection => ({
  id,
  title: id,
  order: 10,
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

function ids(team: Parameters<typeof arrangeSections>[1]) {
  return arrangeSections(teamPageSections, team).map((g) => [g.group, g.sections.map((x) => x.id)])
}

describe('arranging the team page for a role', () => {
  it('works out the role: leader (also for event managers), builder, participant', () => {
    expect(roleOf(leader)).toBe('leader')
    expect(roleOf(makeTeam({ my_role: 'viewer', my_user_id: 'someone-else' }))).toBe('leader')
    expect(roleOf(builder)).toBe('builder')
    expect(roleOf(participant)).toBe('participant')
  })

  it('orders groups per role and sorts within a group, with per-role overrides', () => {
    const sections = [
      s('board', { group: 'ideas' }),
      s('code', { group: 'build', order: 20 }),
      s('repo', { group: 'build', order: 30, orderFor: { leader: 5 } }),
      s('list', { group: 'start', order: 0 }),
      s('loose'),
      s('help', { group: 'help' }),
      s('hidden', { group: 'start', visible: () => false }),
    ]
    const shape = (team: typeof leader) =>
      arrangeSections(sections, team).map(
        (g) => `${g.group}:${g.sections.map((x) => x.id).join(',')}`,
      )
    expect(shape(leader)).toEqual([
      'start:list',
      'build:repo,code',
      'ideas:board',
      'more:loose',
      'help:help',
    ])
    expect(shape(builder)).toEqual([
      'start:list',
      'build:code,repo',
      'ideas:board',
      'more:loose',
      'help:help',
    ])
    expect(shape(participant)).toEqual([
      'start:list',
      'ideas:board',
      'build:code,repo',
      'more:loose',
      'help:help',
    ])
  })

  it('the real sections: everyone starts with the checklist and the quick-start', () => {
    for (const team of [leader, builder, participant]) {
      expect(ids(team)[0]).toEqual(['start', ['readiness', 'quick-start']])
    }
    // The leader gets the team ready, then creates the repository first in "Build".
    expect(ids(leader).map(([g]) => g)).toEqual([
      'start',
      'team',
      'build',
      'ideas',
      'help',
      'settings',
    ])
    expect(ids(leader)[2]).toEqual([
      'build',
      ['repository', 'deployments', 'ai-access', 'ai-budget'],
    ])
    // A builder goes straight to Claude Code and the code.
    expect(ids(builder)[1]).toEqual([
      'build',
      ['install-claude', 'builder-repo', 'repository', 'deployments', 'ai-access', 'ai-budget'],
    ])
    // A participant goes to ideas and design, and never sees builder-only sections.
    expect(ids(participant)[1]).toEqual(['ideas', ['miro-board', 'inspiration']])
    const flat = ids(participant).flatMap(([, list]) => list)
    expect(flat).not.toContain('install-claude')
    expect(flat).not.toContain('builder-repo')
    expect(flat).not.toContain('withdraw')
  })

  it('every section on the page belongs to a group and has whole-sentence link words', () => {
    expect(teamPageSections.filter((x) => x.group === undefined).map((x) => x.id)).toEqual([])
    expect(
      teamPageSections.filter((x) => !x.linkLabel?.startsWith('Go to ')).map((x) => x.id),
    ).toEqual([])
  })
})
