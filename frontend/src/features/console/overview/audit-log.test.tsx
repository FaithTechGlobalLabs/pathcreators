import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { signedIn, stubApi, type Reply } from '../../../app/auth/testing'
import { axe } from '../../../test/axe'
import { Console } from '../Console'
import { consolePanels } from '../registry'
import { actionLabel, detailItems, type AuditEntry } from './_audit-log-api'
import { panel } from './audit-log'

/**
 * E12.S2.T2, C-07: the audit log as a timeline. Filters by event, team, who acted, action and
 * time range; sentences instead of raw keys; deleted accounts read "Deleted account"; details
 * one click away as label and value.
 */

afterEach(() => {
  vi.unstubAllGlobals()
})

const EVENT = '11111111-1111-4111-8111-111111111111'
const OTHER = '44444444-4444-4444-8444-444444444444'
const TEAM = '00000000-0000-4000-8000-000000000002'
const SAM = '55555555-5555-4555-8555-555555555555'

function event(id = EVENT, name = 'Build Night Beirut') {
  return {
    id,
    name,
    status: 'open',
    timezone: 'Asia/Beirut',
    starts_at: '2030-03-10T16:00:00Z',
    ends_at: '2030-03-10T23:00:00Z',
    window_closes_at: '2030-03-10T22:00:00Z',
  }
}

function entry(seq: number, overrides: Partial<AuditEntry> = {}): AuditEntry {
  return {
    seq,
    at: '2030-03-10T16:30:05Z',
    actor: {
      key: `user:${SAM}`,
      type: 'user',
      user_id: SAM,
      name: 'Sam Organiser',
      deleted: false,
    },
    action: 'quota.changed',
    target_type: 'team_quota',
    target_id: 'q-1',
    target_name: null,
    event_id: EVENT,
    event_name: 'Build Night Beirut',
    team_id: TEAM,
    team_name: 'Lamplight',
    details: { before: { budget_usd: 30 }, after: { budget_usd: 45 }, reason: 'Demo' },
    people: {},
    target_deleted: false,
    ...overrides,
  }
}

const SUSPENDED = entry(41, {
  action: 'builder.ai_suspended',
  target_type: 'user',
  target_id: 'maya',
  target_name: 'Maya',
  details: { reason_given: true },
})
const DELETED = entry(39, {
  action: 'team.member_left',
  actor: { key: 'user:x', type: 'user', user_id: 'x', name: 'Deleted account', deleted: true },
  target_type: 'user',
  target_name: 'Deleted account',
  target_deleted: true,
  details: { user_id: 'gone-1', by_user_id: SAM },
  people: {
    'gone-1': { name: 'Deleted account', deleted: true },
    [SAM]: { name: 'Sam Organiser', deleted: false },
  },
})

const facets = {
  scope: 'some_events',
  actors: [
    { key: `user:${SAM}`, type: 'user', user_id: SAM, name: 'Sam Organiser', deleted: false },
    { key: 'user:x', type: 'user', user_id: 'x', name: 'Deleted account', deleted: true },
    { key: 'system:cli', type: 'system', user_id: null, name: 'cli', deleted: false },
  ],
  actions: ['builder.ai_suspended', 'quota.changed', 'team.member_left'],
}

const teams = {
  event_id: EVENT,
  teams: [{ team_id: TEAM, team_name: 'Lamplight' }],
}

function renderViewer(audit: (url: URL) => Reply) {
  const mock = stubApi(signedIn({ roles: ['event-manager'] }), {
    'GET /api/events': () => ({ body: [event(), event(OTHER, 'Code Camp Amman')] }),
    'GET /api/console-actions/audit': (_init, url) => audit(new URL(url, 'http://localhost')),
    'GET /api/console-actions/audit/facets': () => ({ body: facets }),
    [`GET /api/console-overview/events/${EVENT}`]: () => ({ body: teams }),
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <MemoryRouter>
      <QueryClientProvider client={client}>
        <Console panels={[panel]} />
      </QueryClientProvider>
    </MemoryRouter>,
  )
  return { mock, ...view }
}

function auditUrls(mock: ReturnType<typeof stubApi>): URL[] {
  return mock.mock.calls
    .map(([input]) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
      return new URL(url, 'http://localhost')
    })
    .filter((u) => u.pathname === '/api/console-actions/audit')
}

/** The timeline's entries, in order (not the change chips inside them). */
async function entries(): Promise<HTMLElement[]> {
  const timeline = (await screen.findAllByRole('group', { name: 'Audit log entries' }))[0]
  if (!timeline) throw new Error('no timeline')
  return Array.from(timeline.querySelectorAll<HTMLElement>('ol > li'))
}

async function pick(user: ReturnType<typeof userEvent.setup>, filter: string, option: string) {
  const filters = within(screen.getByRole('group', { name: 'Filter the audit log' }))
  await user.click(filters.getByRole('button', { name: new RegExp(`^${filter}`) }))
  await user.click(await screen.findByRole('menuitemradio', { name: option }))
}

describe('the audit log viewer', () => {
  it('is the console section "Audit log"', () => {
    expect(panel).toMatchObject({ id: 'audit-log', title: 'Audit log', section: 'audit' })
    expect(consolePanels.map((p) => p.id)).toContain('audit-log')
  })

  it('reads as sentences with before → after, never raw keys or JSON: no axe violations', async () => {
    const user = userEvent.setup()
    const { container } = renderViewer(() => ({
      body: { entries: [SUSPENDED, entry(40), DELETED], next_before: null },
    }))
    const rows = await entries()
    expect(rows).toHaveLength(3)
    const [suspended, quota, gone] = rows as [HTMLElement, HTMLElement, HTMLElement]
    expect(suspended).toHaveTextContent("Sam Organiser paused a builder's AI access: Maya")
    expect(quota).toHaveTextContent('Sam Organiser changed the AI quota in Lamplight')
    const changes = within(quota).getByRole('list', { name: 'Changes' })
    expect(within(changes).getByText('$30.00 → $45.00')).toBeVisible()
    expect(container).not.toHaveTextContent('quota.changed')
    expect(container).not.toHaveTextContent('{')

    // Details are one click away, as label and value.
    await user.click(within(suspended).getByRole('button', { name: 'View details' }))
    expect(within(suspended).getByText('Reason given')).toBeVisible()
    expect(within(gone).getAllByText('Deleted account')[0]).toBeVisible()
    expect(within(gone).queryByText(/@/)).not.toBeInTheDocument()
    await user.click(within(gone).getByRole('button', { name: 'View details' }))
    // User ids in the details read as names the server resolved, never as raw ids.
    expect(within(gone).queryByText('gone-1')).not.toBeInTheDocument()
    expect(within(gone).getByText('By user id').nextElementSibling).toHaveTextContent(
      'Sam Organiser',
    )
    // Relative times, with the exact time (in the event's zone: Beirut is UTC+2 in March).
    expect(within(quota).getByText(/18:30:05/)).toBeInTheDocument()
    expect((await axe(container)).violations).toEqual([])
  })

  it('filters by team, who, action and time range, each sent to the API', async () => {
    const user = userEvent.setup()
    const { mock } = renderViewer(() => ({ body: { entries: [entry(40)], next_before: null } }))
    await entries()
    expect(auditUrls(mock).at(-1)?.searchParams.get('event_id')).toBe(EVENT)

    await pick(user, 'Team', 'Lamplight')
    await pick(user, 'Who', 'Sam Organiser')
    await user.click(screen.getByRole('button', { name: /^Who/ }))
    expect(await screen.findByRole('menuitemradio', { name: 'PathCreators (cli)' })).toBeVisible()
    await user.keyboard('{Escape}')
    await pick(user, 'What', 'Changed the AI quota')
    await pick(user, 'When', 'Between two times')
    await user.type(screen.getByLabelText('From (Asia/Beirut)'), '2030-03-10T18:00')
    await waitFor(() => {
      const last = auditUrls(mock).at(-1)
      expect(last?.searchParams.get('team_id')).toBe(TEAM)
      expect(last?.searchParams.get('actor')).toBe(`user:${SAM}`)
      expect(last?.searchParams.get('action')).toBe('quota.changed')
      expect(last?.searchParams.get('since')).toBe('2030-03-10T16:00:00.000Z')
    })
    // The filters in force, as chips.
    const chips = screen.getByRole('list', { name: 'Filters' })
    expect(within(chips).getByText('Lamplight')).toBeVisible()
    expect(within(chips).getByText('Changed the AI quota')).toBeVisible()

    await user.type(screen.getByLabelText('Until (Asia/Beirut)'), '2030-03-10T17:00')
    expect(screen.getByText('The end must be after the start.')).toBeVisible()

    await user.click(screen.getByRole('button', { name: 'Clear all' }))
    await waitFor(() => {
      const last = auditUrls(mock).at(-1)
      expect([...(last?.searchParams.keys() ?? [])].sort()).toEqual(['event_id', 'limit'])
    })

    await user.click(screen.getByRole('radio', { name: 'Every event you manage' }))
    expect(screen.getByRole('button', { name: /^Team/ })).toBeDisabled()
    await waitFor(() => {
      expect(auditUrls(mock).at(-1)?.searchParams.has('event_id')).toBe(false)
    })
  })

  it('loads older entries below the newer ones', async () => {
    const user = userEvent.setup()
    const { mock } = renderViewer((url) =>
      url.searchParams.get('before') === '40'
        ? { body: { entries: [DELETED], next_before: null } }
        : { body: { entries: [SUSPENDED, entry(40)], next_before: 40 } },
    )
    expect(await entries()).toHaveLength(2)
    await user.click(screen.getByRole('button', { name: 'Load older entries' }))
    expect(await screen.findByText('That’s everything.')).toBeVisible()
    expect(auditUrls(mock).at(-1)?.searchParams.get('before')).toBe('40')
    const timelines = screen.getAllByRole('group', { name: 'Audit log entries' })
    expect(timelines).toHaveLength(2)
    expect(screen.queryByRole('button', { name: 'Load older entries' })).toBeNull()
  })

  it('explains a refusal', async () => {
    renderViewer(() => ({ status: 403, body: { detail: { code: 'forbidden', message: 'x' } } }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Only this event's managers and FaithTech admins can read its audit log.",
    )
  })
})

describe('audit details', () => {
  it('names every action in words, even ones without their own yet', () => {
    expect(actionLabel('help_request.note_updated')).toBe('Wrote a note on a help request')
    expect(actionLabel('help_request.reopened')).toBe('Reopened (help request)')
    expect(actionLabel('team_environment.paused')).toBe("Paused (team's space)")
    // Nested values read as words, never JSON.
    expect(detailItems({ github: { from: false, to: true } })).toEqual([
      { label: 'Github', value: 'no → yes' },
    ])
  })

  it('read as from → to for changes, and plainly otherwise', () => {
    expect(
      detailItems({
        before: { tokens: 1000, budget_usd: 30 },
        after: { tokens: 5000, budget_usd: 45.5 },
        reason: 'More room',
      }),
    ).toEqual([
      { label: 'Tokens', value: '1,000 → 5,000' },
      { label: 'Budget', value: '$30.00 → $45.50' },
      { label: 'Reason', value: 'More room' },
    ])
    expect(
      detailItems(
        { user_id: 'u1', member_user_ids: ['u1', 'u2'] },
        {
          u1: { name: 'Maya', deleted: false },
          u2: { name: 'Deleted account', deleted: true },
        },
      ),
    ).toEqual([
      { label: 'Person', value: 'Maya' },
      { label: 'Members', value: 'Maya, Deleted account' },
    ])
    // Times in the zone, named; codes as words; ids nobody can read left out or counted (#37).
    expect(
      detailItems(
        {
          role: 'event_manager',
          closes_at: '2030-03-10T19:00:00+00:00',
          event_id: '0b6e4a52-2b8f-4f3c-9d55-3c1b8f2f1e11',
          invite_ids: [
            '1b6e4a52-2b8f-4f3c-9d55-3c1b8f2f1e11',
            '2b6e4a52-2b8f-4f3c-9d55-3c1b8f2f1e11',
          ],
          reason: 'already_member',
        },
        {},
        'Asia/Beirut',
      ),
    ).toEqual([
      { label: 'Role', value: 'Event manager' },
      { label: 'Closes at', value: 'Sun 10 Mar 2030, 21:00 (Asia/Beirut)' },
      { label: 'Invites', value: '2' },
      { label: 'Reason', value: 'Already member' },
    ])
    expect(detailItems({ name: 'bnb-x', on_behalf: true, secret_key: '[removed]' })).toEqual([
      { label: 'Name', value: 'bnb-x' },
      { label: "On the team's behalf", value: 'yes' },
      { label: 'Secret key', value: '[removed]' },
    ])
  })
})
