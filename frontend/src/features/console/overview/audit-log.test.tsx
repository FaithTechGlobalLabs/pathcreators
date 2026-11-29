import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { signedIn, stubApi, type Reply } from '../../../app/auth/testing'
import { axe } from '../../../test/axe'
import { Console } from '../Console'
import { consolePanels } from '../registry'
import { detailItems, type AuditEntry } from './_audit-log-api'
import { panel } from './audit-log'

/**
 * E12.S2.T2: the audit log viewer. Filters by event, team, who acted, action and time range,
 * a page at a time; deleted accounts read "Deleted account"; details are shown as stored.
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

describe('the audit log viewer', () => {
  it('is an overview section after the others', () => {
    expect(panel).toMatchObject({ id: 'audit-log', title: 'Audit log', area: 'overview' })
    expect(consolePanels.filter((p) => p.area === 'overview').at(-1)?.id).toBe('audit-log')
  })

  it('shows who did what, with deleted accounts and details as stored: no axe violations', async () => {
    const { container } = renderViewer(() => ({
      body: { entries: [SUSPENDED, entry(40), DELETED], next_before: null },
    }))
    const table = await screen.findByRole('table', { name: 'Audit log entries' })
    const rows = within(table).getAllByRole('row').slice(1)
    expect(rows).toHaveLength(3)
    expect(within(rows[0] as HTMLElement).getByText("Paused a builder's AI access")).toBeVisible()
    expect(within(rows[0] as HTMLElement).getByText('Maya')).toBeVisible()
    expect(within(rows[0] as HTMLElement).getByText('Reason given')).toBeVisible()
    expect(within(rows[1] as HTMLElement).getByText('$30.00 → $45.00')).toBeVisible()
    expect(within(rows[1] as HTMLElement).getByText('Sam Organiser')).toBeVisible()
    const gone = rows[2] as HTMLElement
    expect(within(gone).getAllByText('Deleted account')[0]).toBeVisible()
    expect(within(gone).queryByText(/@/)).not.toBeInTheDocument()
    // User ids in the details read as names the server resolved, never as raw ids.
    expect(within(gone).queryByText('gone-1')).not.toBeInTheDocument()
    expect(within(gone).getByText('By user id').nextElementSibling).toHaveTextContent(
      'Sam Organiser',
    )
    // Times read in the event's time zone (Beirut is UTC+2 in March).
    expect(within(rows[1] as HTMLElement).getByText(/18:30:05/)).toBeVisible()
    expect((await axe(container)).violations).toEqual([])
  })

  it('filters by team, who, action and time range, each sent to the API', async () => {
    const user = userEvent.setup()
    const { mock } = renderViewer(() => ({ body: { entries: [entry(40)], next_before: null } }))
    await screen.findByRole('table', { name: 'Audit log entries' })
    expect(auditUrls(mock).at(-1)?.searchParams.get('event_id')).toBe(EVENT)

    const filters = within(screen.getByRole('group', { name: 'Filter the audit log' }))
    const teamSelect = filters.getByRole('combobox', { name: 'Team' })
    await waitFor(() => {
      expect(within(teamSelect).getByRole('option', { name: 'Lamplight' })).toBeInTheDocument()
    })
    await user.selectOptions(teamSelect, TEAM)
    await user.selectOptions(screen.getByRole('combobox', { name: 'Who' }), 'Sam Organiser')
    await user.selectOptions(screen.getByRole('combobox', { name: 'What' }), 'Changed the AI quota')
    expect(
      within(screen.getByRole('combobox', { name: 'Who' })).getByRole('option', {
        name: 'PathCreators (cli)',
      }),
    ).toBeInTheDocument()
    await user.type(screen.getByLabelText('From (Asia/Beirut)'), '2030-03-10T18:00')
    await waitFor(() => {
      const last = auditUrls(mock).at(-1)
      expect(last?.searchParams.get('team_id')).toBe(TEAM)
      expect(last?.searchParams.get('actor')).toBe(`user:${SAM}`)
      expect(last?.searchParams.get('action')).toBe('quota.changed')
      expect(last?.searchParams.get('since')).toBe('2030-03-10T16:00:00.000Z')
    })

    await user.type(screen.getByLabelText('Until (Asia/Beirut)'), '2030-03-10T17:00')
    expect(screen.getByText('The end must be after the start.')).toBeVisible()

    await user.click(screen.getByRole('button', { name: 'Clear filters' }))
    await waitFor(() => {
      const last = auditUrls(mock).at(-1)
      expect([...(last?.searchParams.keys() ?? [])].sort()).toEqual(['event_id', 'limit'])
    })

    await user.selectOptions(filters.getByRole('combobox', { name: 'Event' }), '')
    expect(filters.getByRole('combobox', { name: 'Team' })).toBeDisabled()
    await waitFor(() => {
      expect(auditUrls(mock).at(-1)?.searchParams.has('event_id')).toBe(false)
    })
  })

  it('pages back through older entries and forward again', async () => {
    const user = userEvent.setup()
    const { mock } = renderViewer((url) =>
      url.searchParams.get('before') === '40'
        ? { body: { entries: [DELETED], next_before: null } }
        : { body: { entries: [SUSPENDED, entry(40)], next_before: 40 } },
    )
    await screen.findByRole('table', { name: 'Audit log entries' })
    const pages = screen.getByRole('navigation', { name: 'Audit log pages' })
    expect(within(pages).getByRole('button', { name: 'Newer entries' })).toBeDisabled()
    await user.click(within(pages).getByRole('button', { name: 'Older entries' }))
    expect(await within(pages).findByText('Page 2')).toBeVisible()
    await waitFor(() => {
      expect(
        within(screen.getByRole('table', { name: 'Audit log entries' })).getAllByRole('row'),
      ).toHaveLength(2)
    })
    expect(auditUrls(mock).at(-1)?.searchParams.get('before')).toBe('40')
    expect(within(pages).getByRole('button', { name: 'Older entries' })).toBeDisabled()
    await user.click(within(pages).getByRole('button', { name: 'Newer entries' }))
    expect(await within(pages).findByText('Page 1')).toBeVisible()
  })

  it('explains a refusal', async () => {
    renderViewer(() => ({ status: 403, body: { detail: { code: 'forbidden', message: 'x' } } }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Only this event's managers and FaithTech admins can read its audit log.",
    )
  })
})

describe('audit details', () => {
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
      { label: 'Member user ids', value: 'Maya, Deleted account' },
    ])
    expect(detailItems({ name: 'bnb-x', on_behalf: true, secret_key: '[removed]' })).toEqual([
      { label: 'Name', value: 'bnb-x' },
      { label: "On the team's behalf", value: 'yes' },
      { label: 'Secret key', value: '[removed]' },
    ])
  })
})
