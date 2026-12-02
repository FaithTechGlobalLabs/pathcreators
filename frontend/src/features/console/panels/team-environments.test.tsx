import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { callTo, CSRF, type Reply } from '../../../app/auth/testing'
import { axe } from '../../../test/axe'
import { consolePanels } from '../registry'
import type { Environment, Environments, Part } from './_team-environments-api'
import { renderConsolePanels } from '../testing'
import { panel } from './team-environments'

afterEach(() => {
  vi.unstubAllGlobals()
})

const EVENT_ID = '11111111-1111-4111-8111-111111111111'
const TEAM_ID = '22222222-2222-4222-8222-222222222222'
const WAITING_ID = '33333333-3333-4333-8333-333333333333'

function makeEvent(overrides: Record<string, unknown> = {}) {
  return {
    id: EVENT_ID,
    name: 'Build Night Beirut',
    status: 'open',
    timezone: 'UTC',
    starts_at: '2030-03-10T18:00:00Z',
    ends_at: '2030-03-10T23:30:00Z',
    ...overrides,
  }
}

function makePart(overrides: Partial<Part> = {}): Part {
  return {
    part: 'namespace',
    title: 'Hosting space',
    state: 'succeeded',
    attempts: 1,
    next_attempt_at: null,
    last_attempt_at: '2030-03-10T18:00:00Z',
    succeeded_at: '2030-03-10T18:00:00Z',
    last_error: null,
    details: {},
    ...overrides,
  }
}

function makeEnv(overrides: Partial<Environment> = {}): Environment {
  return {
    team_id: TEAM_ID,
    team_name: 'Lumen',
    event_id: EVENT_ID,
    state: 'awaiting_repo',
    state_label: 'Waiting for its code',
    namespace: 'team-lumen',
    database_name: 'team_lumen',
    db_secret_ref: 'team-lumen-db',
    last_error: null,
    updated_at: '2030-03-10T18:00:00Z',
    parts: [makePart(), makePart({ part: 'database', title: 'Database' })],
    database_size: {
      state: 'ok',
      bytes: 10 * 1024 * 1024,
      limit_mb: 500,
      checked_at: '2030-03-10T18:00:00Z',
      cleanup_until: null,
      maintenance_pending: null,
      maintenance_error: null,
    },
    ...overrides,
  }
}

function makeList(overrides: Partial<Environments> = {}): Environments {
  return {
    event_id: EVENT_ID,
    provisioning_enabled: true,
    environments: [makeEnv()],
    approved_without_environment: [],
    ...overrides,
  }
}

const failed = makeEnv({
  state: 'failed',
  state_label: 'Setup failed',
  last_error: 'The database server refused the connection.',
  parts: [
    makePart(),
    makePart({
      part: 'database',
      title: 'Database',
      state: 'failed',
      attempts: 5,
      succeeded_at: null,
      last_error: 'The database server refused the connection.',
    }),
  ],
})

function renderPanel(routes: Record<string, (init?: RequestInit) => Reply>) {
  return renderConsolePanels([panel], {
    'GET /api/events': () => ({ body: [makeEvent()] }),
    ...routes,
  })
}

/** Re-provisioning a part lives in the part's "⋯" menu (C-09). */
async function openReprovision(user: ReturnType<typeof userEvent.setup>, part: string) {
  await user.click(await screen.findByRole('button', { name: `More for ${part} of Lumen` }))
  await user.click(await screen.findByRole('menuitem', { name: 'Re-provision…' }))
}

const listUrl = `/api/team-environments/events/${EVENT_ID}`

describe('team environments panel', () => {
  it('is registered on the console', () => {
    expect(panel).toMatchObject({
      id: 'team-environments',
      title: 'Team environments',
      section: 'environments',
    })
    expect(consolePanels.map((p) => p.id)).toContain('team-environments')
  })

  it('shows each part and the last error for a failed team, and Retry asks for another try', async () => {
    const user = userEvent.setup()
    let current = failed
    const { mock, container } = renderPanel({
      [`GET ${listUrl}`]: () => ({ body: makeList({ environments: [current] }) }),
      [`POST /api/team-environments/teams/${TEAM_ID}/retry`]: () => {
        current = makeEnv({ state: 'provisioning', state_label: 'Being set up' })
        return { body: current }
      },
    })
    const team = (await screen.findByRole('heading', { name: 'Lumen' })).closest('li')
    if (!team) throw new Error('no team item')
    expect(within(team).getByText('Setup failed')).toBeVisible()
    const parts = within(team).getByRole('list', { name: "Parts of Lumen's environment" })
    expect(within(parts).getByText('Hosting space')).toBeVisible()
    expect(within(parts).getByText('Database')).toBeVisible()
    expect(within(parts).getByText('Failed')).toBeVisible()
    expect(within(parts).getByText('5 attempts')).toBeVisible()
    expect(within(parts).getByText('The database server refused the connection.')).toBeVisible()
    expect((await axe(container)).violations).toEqual([])

    await user.click(screen.getByRole('button', { name: 'Retry Lumen' }))
    await waitFor(() => {
      expect(callTo(mock, `/api/team-environments/teams/${TEAM_ID}/retry`).count).toBe(1)
    })
    const call = callTo(mock, `/api/team-environments/teams/${TEAM_ID}/retry`)
    expect(call.body).toBeUndefined()
    expect(call.headers.get('X-CSRF-Token')).toBe(CSRF)
    expect(await screen.findByText('Being set up')).toBeVisible()
  })

  it('shows when an early-approved team is scheduled to be set up (E13.S2)', async () => {
    const scheduled = makeEnv({
      state: 'approved',
      state_label: 'Approved',
      scheduled_for: '2030-03-07T18:00:00Z',
      parts: [makePart({ state: 'pending', succeeded_at: null })],
    })
    renderPanel({
      [`GET ${listUrl}`]: () => ({ body: makeList({ environments: [scheduled] }) }),
    })
    expect(await screen.findByText(/^Scheduled for /)).toHaveTextContent(
      'nothing costs money before then',
    )
  })

  it('shows the API’s words when an action fails', async () => {
    const user = userEvent.setup()
    renderPanel({
      [`GET ${listUrl}`]: () => ({ body: makeList({ environments: [failed] }) }),
      [`POST /api/team-environments/teams/${TEAM_ID}/retry`]: () => ({
        status: 409,
        body: {
          detail: {
            code: 'nothing_to_retry',
            message: 'Nothing has failed, so there is nothing to retry.',
          },
        },
      }),
    })
    await user.click(await screen.findByRole('button', { name: 'Retry Lumen' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Nothing has failed, so there is nothing to retry.',
    )
  })

  it('asks before re-provisioning one part, then sends it', async () => {
    const user = userEvent.setup()
    const { mock } = renderPanel({
      [`GET ${listUrl}`]: () => ({ body: makeList() }),
      [`POST /api/team-environments/teams/${TEAM_ID}/parts/database/reprovision`]: () => ({
        body: makeEnv(),
      }),
    })
    await openReprovision(user, 'Database')
    const dialog = await screen.findByRole('dialog', { name: "Set up Lumen's database again?" })
    // The part works, so the dialog says what re-running it does to the team.
    expect(within(dialog).getByText(/may notice a short pause/)).toBeVisible()
    expect(
      callTo(mock, `/api/team-environments/teams/${TEAM_ID}/parts/database/reprovision`).count,
    ).toBe(0)

    await user.click(within(dialog).getByRole('button', { name: 'Re-provision' }))
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    })
    expect(
      callTo(mock, `/api/team-environments/teams/${TEAM_ID}/parts/database/reprovision`).count,
    ).toBe(1)
    expect(
      callTo(mock, `/api/team-environments/teams/${TEAM_ID}/parts/namespace/reprovision`).count,
    ).toBe(0)
  })

  it('starts provisioning for an approved team that has no environment yet', async () => {
    const user = userEvent.setup()
    const { mock } = renderPanel({
      [`GET ${listUrl}`]: () => ({
        body: makeList({
          environments: [],
          approved_without_environment: [{ team_id: WAITING_ID, team_name: 'Kindle' }],
        }),
      }),
      [`POST /api/team-environments/teams/${WAITING_ID}/provision`]: () => ({
        body: makeEnv({ team_id: WAITING_ID, team_name: 'Kindle', state: 'provisioning' }),
      }),
    })
    expect(await screen.findByRole('heading', { name: 'Kindle' })).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Start provisioning for Kindle' }))
    await waitFor(() => {
      expect(callTo(mock, `/api/team-environments/teams/${WAITING_ID}/provision`).count).toBe(1)
    })
  })

  it('keeps status visible but turns actions off when provisioning is not running', async () => {
    renderPanel({
      [`GET ${listUrl}`]: () => ({
        body: makeList({
          provisioning_enabled: false,
          environments: [failed],
          approved_without_environment: [{ team_id: WAITING_ID, team_name: 'Kindle' }],
        }),
      }),
    })
    expect(await screen.findByText("Provisioning isn't running on this server.")).toBeVisible()
    expect(screen.getByText('Setup failed')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Retry Lumen' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'More for Database of Lumen' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Start provisioning for Kindle' })).toBeDisabled()
  })

  it('flags a database near its size limit and offers maintenance', async () => {
    const user = userEvent.setup()
    const { mock } = renderPanel({
      [`GET ${listUrl}`]: () => ({
        body: makeList({
          environments: [
            makeEnv({
              database_size: {
                state: 'near_limit',
                bytes: 420 * 1024 * 1024,
                limit_mb: 500,
                checked_at: '2030-03-10T18:00:00Z',
                cleanup_until: null,
                maintenance_pending: null,
                maintenance_error: null,
              },
            }),
          ],
        }),
      }),
      [`POST /api/team-environments/teams/${TEAM_ID}/database/maintenance`]: () => ({
        body: makeEnv(),
      }),
    })
    expect(await screen.findByText('Near its size limit')).toBeVisible()
    expect(screen.getByText('420 MB of 500 MB (84%)')).toBeVisible()
    expect(screen.queryByRole('button', { name: /End cleanup/ })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: "Compact Lumen's database" }))
    const dialog = screen.getByRole('dialog', { name: "Compact Lumen's database?" })
    await user.click(within(dialog).getByRole('button', { name: 'Compact' }))
    await waitFor(() => {
      expect(
        callTo(mock, `/api/team-environments/teams/${TEAM_ID}/database/maintenance`).count,
      ).toBe(1)
    })
    expect(
      callTo(mock, `/api/team-environments/teams/${TEAM_ID}/database/maintenance`).body,
    ).toEqual({ action: 'compact' })
  })

  it('flags the teams at and near their database limit at the top, and on each team', async () => {
    const size = (state: Environment['database_size']['state'], mb: number) => ({
      state,
      bytes: mb * 1024 * 1024,
      limit_mb: 500,
      checked_at: '2030-03-10T18:00:00Z',
      cleanup_until: null,
      maintenance_pending: null,
      maintenance_error: null,
    })
    const team = (id: string, name: string, database_size: Environment['database_size']) =>
      makeEnv({ team_id: id, team_name: name, database_size })
    const { container } = renderPanel({
      [`GET ${listUrl}`]: () => ({
        body: makeList({
          environments: [
            team('a1111111-1111-4111-8111-111111111111', 'Lumen', size('read_only', 510)),
            team('a2222222-2222-4222-8222-222222222222', 'Orbit', size('stopped', 640)),
            team('a3333333-3333-4333-8333-333333333333', 'Nova', size('near_limit', 401)),
            team('a4444444-4444-4444-8444-444444444444', 'Ember', size('ok', 12)),
          ],
        }),
      }),
    })
    const summary = await screen.findByRole('status', { name: 'Database space' })
    expect(summary).toHaveTextContent('2 teams at the limit: Lumen and Orbit.')
    expect(summary).toHaveTextContent("They can't save anything new")
    expect(summary).toHaveTextContent('1 team near the limit (80% or more): Nova.')
    expect(summary).not.toHaveTextContent('Ember')

    const item = (name: string) => {
      const li = screen.getByRole('heading', { name }).closest('li')
      if (!li) throw new Error(`no item for ${name}`)
      return li
    }
    expect(within(item('Lumen')).getByText('Database full')).toBeVisible()
    expect(within(item('Orbit')).getByText('Database full')).toBeVisible()
    expect(within(item('Nova')).getByText('Database nearly full')).toBeVisible()
    expect(within(item('Nova')).getByText('401 MB of 500 MB (80%)')).toBeVisible()
    expect(within(item('Ember')).queryByText(/Database (nearly )?full/)).not.toBeInTheDocument()
    expect((await axe(container)).violations).toEqual([])
  })

  it('shows no database summary when every team has room', async () => {
    renderPanel({ [`GET ${listUrl}`]: () => ({ body: makeList() }) })
    expect(await screen.findByRole('heading', { name: 'Lumen' })).toBeVisible()
    expect(screen.queryByRole('status', { name: 'Database space' })).not.toBeInTheDocument()
    expect(screen.getByText('10 MB of 500 MB (2%)')).toBeVisible()
  })

  it('shows a maintenance action waiting for the worker, and a failed one', async () => {
    renderPanel({
      [`GET ${listUrl}`]: () => ({
        body: makeList({
          environments: [
            makeEnv({
              database_size: {
                state: 'read_only',
                bytes: 520 * 1024 * 1024,
                limit_mb: 500,
                checked_at: '2030-03-10T18:00:00Z',
                cleanup_until: null,
                maintenance_pending: 'compact',
                maintenance_error:
                  'The teams database server refused to run compact (SQLSTATE 57014).',
              },
            }),
          ],
        }),
      }),
    })
    expect(await screen.findByText('Compacting… this takes a moment.')).toBeVisible()
    expect(screen.getByText(/The last maintenance action failed/)).toBeVisible()
    expect(screen.getByRole('button', { name: "Compact Lumen's database" })).toBeDisabled()
  })

  it('shows a team whose environment is being removed', async () => {
    renderPanel({
      [`GET ${listUrl}`]: () => ({
        body: makeList({
          environments: [makeEnv({ state: 'removing', state_label: 'Being removed' })],
        }),
      }),
    })
    expect(await screen.findByText('Being removed')).toBeVisible()
  })

  it('shows when a cleanup window closes and lets it end early', async () => {
    renderPanel({
      [`GET ${listUrl}`]: () => ({
        body: makeList({
          environments: [
            makeEnv({
              database_size: {
                state: 'cleanup',
                bytes: 520 * 1024 * 1024,
                limit_mb: 500,
                checked_at: new Date().toISOString(),
                cleanup_until: '2030-03-10T19:45:00Z',
                maintenance_pending: null,
                maintenance_error: null,
              },
            }),
          ],
        }),
      }),
    })
    expect(
      await screen.findByText(/^Cleanup window open until .*19:45, writes allowed$/),
    ).toBeVisible()
    expect(screen.getByText('Cleanup window, writes allowed')).toBeVisible()
    const summary = screen.getByRole('status', { name: 'Database space' })
    expect(summary).toHaveTextContent('1 team in a cleanup window, writes allowed: Lumen.')
    expect(summary).not.toHaveTextContent('at the limit')
    expect(screen.getByRole('button', { name: 'End cleanup for Lumen' })).toBeEnabled()
    expect(
      screen.queryByRole('button', { name: 'Open cleanup window for Lumen' }),
    ).not.toBeInTheDocument()
  })

  it('says plainly when the person manages no events', async () => {
    renderPanel({ 'GET /api/events': () => ({ body: [] }) })
    expect(
      await screen.findByRole('heading', { name: 'You don’t manage any events yet' }),
    ).toBeVisible()
  })

  it('says plainly when the person may not manage the event', async () => {
    renderPanel({
      [`GET ${listUrl}`]: () => ({
        status: 403,
        body: { detail: { code: 'forbidden', message: 'forbidden' } },
      }),
    })
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Your account can't manage this event.",
    )
  })

  it('lets the person pick between events, defaulting to the one that is on now', async () => {
    const user = userEvent.setup()
    const OTHER = '44444444-4444-4444-8444-444444444444'
    renderPanel({
      'GET /api/events': () => ({
        body: [makeEvent({ id: OTHER, name: 'Last Year', status: 'ended' }), makeEvent()],
      }),
      [`GET ${listUrl}`]: () => ({ body: makeList() }),
      [`GET /api/team-environments/events/${OTHER}`]: () => ({
        body: makeList({ event_id: OTHER, environments: [makeEnv({ team_name: 'Ember' })] }),
      }),
    })
    // One picker for the whole console (C-04/C-06), on the event that is on now.
    const picker = await screen.findByRole('button', { name: /^Event: Build Night Beirut, Open/ })
    expect(await screen.findByRole('heading', { name: 'Lumen' })).toBeVisible()
    await user.click(picker)
    await user.click(await screen.findByRole('menuitemradio', { name: /Last Year/ }))
    expect(await screen.findByRole('heading', { name: 'Ember' })).toBeVisible()
  })
})
