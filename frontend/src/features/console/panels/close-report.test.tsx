import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { callTo, signedIn, stubApi, type Reply } from '../../../app/auth/testing'
import { axe } from '../../../test/axe'
import { Console } from '../Console'
import { panel, type CloseReport } from './close-report'

afterEach(() => {
  vi.unstubAllGlobals()
})

const EVENT_ID = '11111111-1111-4111-8111-111111111111'
const reportUrl = `/api/team-close/events/${EVENT_ID}/report`

const ROW: CloseReport['teams'][number] = {
  team_id: 'team-1',
  team_name: 'Lamplight',
  environment_state: 'archived',
  repository: 'transferred',
  transferred_to: 'lena-leads',
  transfer_notice_until: null,
  app: 'removed',
  database: 'deleted',
  finished: true,
  errors: [],
  steps: [],
}

function makeReport(overrides: Partial<CloseReport> = {}): CloseReport {
  return {
    event_id: EVENT_ID,
    event_name: 'Build Night Beirut',
    closed: true,
    closes_at: '2030-03-10T22:00:00Z',
    policy_enabled: true,
    clean: true,
    periods: { repo_transfer_days: 30, app_keep_days: 14, database_keep_days: 30 },
    summary: {
      teams: 1,
      finished: 1,
      in_progress: 0,
      failed: 0,
      repositories_transferred: 1,
      repositories_kept: 0,
      apps_removed: 1,
      databases_copied: 1,
      databases_deleted: 1,
    },
    teams: [
      {
        team_id: 'team-1',
        team_name: 'Lamplight',
        environment_state: 'archived',
        repository: 'transferred',
        transferred_to: 'lena-leads',
        transfer_notice_until: null,
        app: 'removed',
        database: 'deleted',
        finished: true,
        errors: [],
        steps: [],
      },
    ],
    ...overrides,
  }
}

function renderPanel(routes: Record<string, (init?: RequestInit) => Reply>) {
  const mock = stubApi(signedIn({ roles: ['event-manager'] }), {
    'GET /api/events': () => ({
      body: [
        {
          id: EVENT_ID,
          name: 'Build Night Beirut',
          status: 'past',
          timezone: 'UTC',
          starts_at: '2030-03-10T16:00:00Z',
          ends_at: '2030-03-10T23:30:00Z',
        },
      ],
    }),
    ...routes,
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <main>
        <Console panels={[panel]} />
      </main>
    </QueryClientProvider>,
  )
  return { mock, ...view }
}

describe('Close report panel (E13.S2)', () => {
  it("shows a clean report with each team's outcome and a CSV export", async () => {
    const { container } = renderPanel({ [`GET ${reportUrl}`]: () => ({ body: makeReport() }) })
    expect(await screen.findByText('No failures')).toBeInTheDocument()
    const row = screen.getByRole('row', { name: /Lamplight/ })
    expect(within(row).getByText('Moved to the leader (lena-leads)')).toBeInTheDocument()
    expect(within(row).getByText('Removed')).toBeInTheDocument()
    expect(within(row).getByText('Deleted')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Export as CSV' })).toHaveAttribute(
      'href',
      `${reportUrl}.csv`,
    )
    expect(await axe(container)).toHaveNoViolations()
  })

  it('lists failures and retries a step', async () => {
    const failed = makeReport({
      clean: false,
      summary: { ...makeReport().summary, failed: 1, finished: 0 },
      teams: [
        {
          ...ROW,
          repository: 'archived',
          transferred_to: null,
          database: 'failed',
          finished: false,
          errors: ['Copy the database: pg_dump failed'],
          steps: [
            {
              step: 'database_dump',
              title: 'Copy the database',
              state: 'failed',
              due_at: '2030-03-10T22:00:00Z',
              finished_at: null,
              attempts: 5,
              next_attempt_at: null,
              last_error: 'pg_dump failed',
              reason: null,
            },
          ],
        },
      ],
    })
    const { mock } = renderPanel({
      [`GET ${reportUrl}`]: () => ({ body: failed }),
      [`POST /api/team-close/events/${EVENT_ID}/teams/team-1/steps/database_dump/retry`]: () => ({
        body: makeReport(),
      }),
    })
    expect(await screen.findByText('1 with failures')).toBeInTheDocument()
    expect(screen.getByText(/pg_dump failed/)).toBeInTheDocument()
    await userEvent.click(
      screen.getByRole('button', { name: 'Retry “Copy the database” for Lamplight' }),
    )
    expect(await screen.findByText('No failures')).toBeInTheDocument()
    expect(
      callTo(mock, `/api/team-close/events/${EVENT_ID}/teams/team-1/steps/database_dump/retry`)
        .count,
    ).toBe(1)
  })

  it('lets the manager cancel a move during its notice', async () => {
    let cancelled = false
    const pending = makeReport({
      teams: [
        {
          ...ROW,
          repository: 'transfer_requested',
          transferred_to: null,
          transfer_notice_until: '2030-03-11T12:00:00Z',
          finished: false,
        },
      ],
    })
    const { mock } = renderPanel({
      [`GET ${reportUrl}`]: () => ({ body: cancelled ? makeReport() : pending }),
      'POST /api/team-close/teams/team-1/transfer/cancel': () => {
        cancelled = true
        return { body: {} }
      },
    })
    await userEvent.click(
      await screen.findByRole('button', { name: "Cancel the move of Lamplight's repository" }),
    )
    expect(await screen.findByText('Moved to the leader (lena-leads)')).toBeInTheDocument()
    expect(callTo(mock, '/api/team-close/teams/team-1/transfer/cancel').count).toBe(1)
  })

  it('says when there is nothing to report yet', async () => {
    renderPanel({
      [`GET ${reportUrl}`]: () => ({ body: makeReport({ closed: false, teams: [] }) }),
    })
    expect(await screen.findByText(/fills in once the event closes/)).toBeInTheDocument()
  })
})
