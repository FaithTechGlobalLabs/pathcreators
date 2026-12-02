import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { callTo, CSRF, problem, type Reply } from '../../../app/auth/testing'
import { axe } from '../../../test/axe'
import type { HelpDetail, Inbox, InboxItem } from '../../help/api'
import { consolePanels } from '../registry'
import { renderConsolePanels } from '../testing'
import { panel } from './help-inbox'

afterEach(() => {
  vi.unstubAllGlobals()
})

const EVENT_ID = '11111111-1111-4111-8111-111111111111'
const REQUEST_ID = '44444444-4444-4444-8444-444444444444'
const SAM = { user_id: 'u-sam', display_name: 'Sam Manager' }
const RUTH = { user_id: 'u-ruth', display_name: 'Ruth Manager' }

function makeItem(overrides: Partial<InboxItem> = {}): InboxItem {
  return {
    id: REQUEST_ID,
    status: 'open',
    source: 'creator',
    team_id: 'team-1',
    team_name: 'Lamplight',
    raised_by: { user_id: 'u-daniel', display_name: 'Daniel Saad' },
    message: "Claude Code says it can't reach the gateway.",
    created_at: '2030-03-10T18:05:00Z',
    updated_at: '2030-03-10T18:05:00Z',
    assigned_at: null,
    resolved_at: null,
    handled_by: null,
    note: null,
    doctor: { overall: 'fail', failed: 1, warnings: 1, creator_version: '1.2.3' },
    redactions: 1,
    ...overrides,
  }
}

function makeInbox(items: InboxItem[], overrides: Partial<Inbox> = {}): Inbox {
  const counts = { open: 0, in_progress: 0, resolved: 0 }
  for (const i of items) counts[i.status] += 1
  return { event_id: EVENT_ID, counts, requests: items, managers: [RUTH, SAM], ...overrides }
}

function makeDetail(item: InboxItem): HelpDetail {
  return {
    ...item,
    team_context: {
      team: { status: 'approved', members: 2, builders: 1 },
      event: { status: 'open' },
      environment: { state: 'failed', last_error: 'The database server refused the connection.' },
      repository: { stage: 'failed', full_name: 'faithtech/lamplight', last_error: null },
      app: { deployed: false, url: null },
    },
    doctor_report: {
      creator_version: '1.2.3',
      overall: 'fail',
      checks: [
        { id: 'signin', title: 'Sign-in', status: 'ok', message: 'Signed in as Daniel.' },
        {
          id: 'gateway',
          title: 'AI gateway',
          status: 'fail',
          message: "The AI gateway didn't answer.",
          fix: 'Check your internet connection.',
        },
      ],
    },
  }
}

function renderInbox(routes: Record<string, (init?: RequestInit, url?: string) => Reply>) {
  return renderConsolePanels([panel], {
    'GET /api/events': () => ({
      body: [
        {
          id: EVENT_ID,
          name: 'Build Night Beirut',
          status: 'open',
          timezone: 'UTC',
          starts_at: '2030-03-10T16:00:00Z',
          ends_at: '2030-03-10T23:30:00Z',
        },
      ],
    }),
    ...routes,
  })
}

const inboxUrl = `/api/help/events/${EVENT_ID}`
const requestUrl = `/api/help/requests/${REQUEST_ID}`

/** The open request: the detail pane beside the queue (C-08). */
async function requestItem() {
  return within(await screen.findByRole('region', { name: 'Help request from Lamplight' }))
}

describe('help inbox panel (E11.S2)', () => {
  it('is registered as the console section "Help"', () => {
    expect(panel).toMatchObject({ id: 'help-inbox', title: 'Help requests', section: 'help' })
    expect(consolePanels.map((p) => p.id)).toContain('help-inbox')
  })

  it('lists a request with its doctor result, then assigns and resolves it', async () => {
    const user = userEvent.setup()
    let current = makeItem()
    const { mock, container } = renderInbox({
      [`GET ${inboxUrl}`]: () => ({ body: makeInbox([current]) }),
      [`PATCH ${requestUrl}`]: (init) => {
        const change = JSON.parse(init?.body as string) as Record<string, unknown>
        if ('handled_by_user_id' in change) {
          current = makeItem({ ...current, handled_by: RUTH, status: 'in_progress' })
        }
        if (change.status) current = makeItem({ ...current, status: change.status as 'resolved' })
        if (typeof change.note === 'string') current = makeItem({ ...current, note: change.note })
        return { body: makeDetail(current) }
      },
    })
    const item = await requestItem()
    expect(item.getByText('Open', { selector: ':not(option)' })).toBeVisible()
    expect(item.getByText('Doctor: 1 failed')).toBeVisible()
    expect(item.getByText("Claude Code says it can't reach the gateway.")).toBeVisible()
    expect(item.getByText(/asked from Creator/)).toBeVisible()
    expect(
      item.getByText('One thing that looked like a password or key was removed.'),
    ).toBeVisible()
    expect(screen.getByRole('radio', { name: 'Open 1' })).toBeVisible()
    // The queue: team, who asked and the first line.
    const queue = screen.getByRole('list', { name: 'Help requests' })
    expect(
      within(queue).getByRole('button', { name: /Lamplight.*Daniel Saad: Claude Code says/ }),
    ).toHaveAttribute('aria-current', 'true')
    expect(await axe(container)).toHaveNoViolations()

    await user.selectOptions(item.getByLabelText('Assigned to'), 'u-ruth')
    expect(await item.findByText('Assigned. They get an email.')).toBeVisible()
    const assigned = callTo(mock, requestUrl)
    expect(assigned.body).toEqual({ handled_by_user_id: 'u-ruth' })
    expect(assigned.headers.get('X-CSRF-Token')).toBe(CSRF)
    await waitFor(() => {
      expect(item.getByText('In progress', { selector: ':not(option)' })).toBeVisible()
    })

    await user.type(item.getByLabelText('Note for the member'), 'The gateway is back.')
    await user.click(item.getByRole('button', { name: 'Save note' }))
    expect(await item.findByText('Note saved.')).toBeVisible()
    expect(callTo(mock, requestUrl, 1).body).toEqual({ note: 'The gateway is back.' })

    await user.selectOptions(item.getByLabelText('Status'), 'resolved')
    expect(await item.findByText('Resolved. The member gets an email.')).toBeVisible()
    expect(callTo(mock, requestUrl, 2).body).toEqual({ status: 'resolved' })
    expect(await axe(container)).toHaveNoViolations()
  })

  it('"Assign to me" takes the request and starts it; "Resolve" closes it', async () => {
    const user = userEvent.setup()
    const ME = { user_id: 'user-1', display_name: 'Maya Cohen' }
    let current = makeItem()
    const { mock } = renderInbox({
      [`GET ${inboxUrl}`]: () => ({ body: makeInbox([current], { managers: [ME, RUTH] }) }),
      [`PATCH ${requestUrl}`]: (init) => {
        const change = JSON.parse(init?.body as string) as Record<string, unknown>
        if (change.handled_by_user_id) {
          current = makeItem({ ...current, handled_by: ME, status: 'in_progress' })
        }
        if (change.status === 'resolved') current = makeItem({ ...current, status: 'resolved' })
        return { body: makeDetail(current) }
      },
    })
    const item = await requestItem()
    await user.click(await item.findByRole('button', { name: 'Assign to me' }))
    await waitFor(() => {
      expect(callTo(mock, requestUrl).body).toEqual({
        handled_by_user_id: 'user-1',
        status: 'in_progress',
      })
    })
    expect(await screen.findByText('Maya Cohen has it')).toBeVisible()
    expect(item.queryByRole('button', { name: 'Assign to me' })).toBeNull()

    await user.click(item.getByRole('button', { name: 'Resolve' }))
    await waitFor(() => {
      expect(callTo(mock, requestUrl, 1).body).toEqual({ status: 'resolved' })
    })
  })

  it('shows the team context and the doctor report on demand', async () => {
    const user = userEvent.setup()
    const { container } = renderInbox({
      [`GET ${inboxUrl}`]: () => ({ body: makeInbox([makeItem()]) }),
      [`GET ${requestUrl}`]: () => ({ body: makeDetail(makeItem()) }),
    })
    const item = await requestItem()
    await user.click(item.getByRole('button', { name: 'Show the team context and doctor report' }))
    const checks = await item.findByRole('list', { name: 'Doctor checks' })
    expect(within(checks).getByText(/Failed: AI gateway\./)).toBeVisible()
    expect(within(checks).getByText('Fix: Check your internet connection.')).toBeVisible()
    expect(item.getByText('faithtech/lamplight', { exact: false })).toBeVisible()
    expect(item.getByText('The database server refused the connection.')).toBeVisible()
    expect(await axe(container)).toHaveNoViolations()
  })

  it('filters by status', async () => {
    const user = userEvent.setup()
    const { mock } = renderInbox({
      [`GET ${inboxUrl}`]: (_init, url) => {
        const resolved = String(url).includes('status=resolved')
        return { body: makeInbox(resolved ? [] : [makeItem()]) }
      },
    })
    await requestItem()
    await user.click(screen.getByRole('radio', { name: /^Resolved/ }))
    expect(await screen.findByText('Nothing here')).toBeVisible()
    expect(screen.getByRole('radio', { name: /^Resolved/ })).toHaveAttribute('aria-checked', 'true')
    const urls = mock.mock.calls.map(([u]) => (typeof u === 'string' ? u : ''))
    expect(urls).toContain(`${inboxUrl}?status=resolved`)
  })

  it('on a phone, picks the status from a list, so no filter is cut off (#38)', async () => {
    vi.stubGlobal('matchMedia', (query: string) => ({
      matches: false,
      media: query,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
    }))
    const user = userEvent.setup()
    const { mock } = renderInbox({
      [`GET ${inboxUrl}`]: (_init, url) => {
        const resolved = String(url).includes('status=resolved')
        return { body: makeInbox(resolved ? [] : [makeItem()]) }
      },
    })
    const select = await screen.findByRole('combobox', { name: 'Show requests' })
    expect(screen.queryByRole('radio')).toBeNull()
    await user.selectOptions(select, 'resolved')
    expect(await screen.findByText('Nothing here')).toBeVisible()
    const urls = mock.mock.calls.map(([u]) => (typeof u === 'string' ? u : ''))
    expect(urls).toContain(`${inboxUrl}?status=resolved`)
  })

  it('explains an empty inbox, and a refusal', async () => {
    const { container, unmount } = renderInbox({
      [`GET ${inboxUrl}`]: () => ({ body: makeInbox([]) }),
    })
    expect(await screen.findByText('No help requests yet')).toBeVisible()
    expect(await axe(container)).toHaveNoViolations()
    unmount()

    renderInbox({ [`GET ${inboxUrl}`]: () => problem(403, 'forbidden') })
    expect(await screen.findByRole('alert')).toHaveTextContent("can't manage this event")
  })

  it('shows what the server said when a change is refused', async () => {
    const user = userEvent.setup()
    renderInbox({
      [`GET ${inboxUrl}`]: () => ({ body: makeInbox([makeItem()]) }),
      [`PATCH ${requestUrl}`]: () => ({
        status: 422,
        body: {
          detail: {
            code: 'not_a_manager',
            message: "You can only assign a request to one of this event's managers.",
          },
        },
      }),
    })
    const item = await requestItem()
    await user.selectOptions(item.getByLabelText('Assigned to'), 'u-sam')
    expect(await item.findByRole('alert')).toHaveTextContent("one of this event's managers")
  })
})
