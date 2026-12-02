import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { applyRouteGuards } from '../../../app/auth/guards'
import { problem, signedIn, stubApi, type Reply } from '../../../app/auth/testing'
import { axePage } from '../../../test/axe'
import type { Team } from '../../teams/api'
import { makeInvites, memberView } from '../../teams/testing'
import { routes } from '../routes'
import type { TeamDiagnostics } from './app-logs'

afterEach(() => {
  vi.unstubAllGlobals()
})

const LOG = 'https://github.com/faithtech-builds/bn1-lamplight-0a/actions/runs/900/attempts/1'
const BROKEN = "SyntaxError: '(' was never closed"

function failedDeploy() {
  return {
    id: 'd-2',
    commit_sha: 'b4d0000000000000000000000000000000000000',
    short_sha: 'b4d0000',
    status: 'failed' as const,
    started_at: '2030-01-05T10:00:00Z',
    finished_at: '2030-01-05T10:02:00Z',
    log_url: LOG,
    actor: 'lena-builds',
    message: null,
  }
}

function diagnostics(overrides: Partial<TeamDiagnostics> = {}): TeamDiagnostics {
  return {
    team_id: 'team-1',
    app_url: 'https://lamplight.bn1.apps.pathcreators.example',
    state: 'failed',
    latest: failedDeploy(),
    live: null,
    recent: [failedDeploy()],
    live_sha: null,
    build: {
      deployment_id: 'd-2',
      run_id: 900,
      run_attempt: 1,
      commit_sha: 'b4d0000000000000000000000000000000000000',
      job: 'deploy',
      failed_steps: ['Build and deploy'],
      text: `File "/srv/app/main.py", line 24\n${BROKEN}\n##[error]Process completed with exit code 1.`,
      truncated: true,
      fetched_at: '2030-01-05T10:03:00Z',
    },
    build_pending: false,
    build_error: null,
    app_logs: {
      collected_at: '2030-01-05T10:04:00Z',
      pods: [
        { pod: 'web-1', phase: 'Running', ready: false, restarts: 3, reason: 'CrashLoopBackOff' },
      ],
      logs: [
        {
          pod: 'web-1',
          container: 'web',
          previous: true,
          init: false,
          text: `Starting the app with password=[removed]\n${BROKEN}`,
          truncated: false,
        },
      ],
      error: null,
    },
    ...overrides,
  }
}

function renderTeam(team: Team, reply: () => Reply) {
  const mock = stubApi(signedIn({ id: team.my_user_id }), {
    'GET /api/teams/team-1': () => ({ body: team }),
    'GET /api/teams/team-1/invites': () => ({ body: makeInvites() }),
    'GET /api/team-context/teams/team-1': reply,
  })
  const router = createMemoryRouter(applyRouteGuards(routes, []), {
    initialEntries: ['/teams/team-1?tab=build'],
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <main>
        <RouterProvider router={router} />
      </main>
    </QueryClientProvider>,
  )
  return { ...view, mock }
}

async function logsSection() {
  const heading = await screen.findByRole('heading', { name: 'App logs and errors' })
  const section = heading.closest('section')
  if (!section) throw new Error('no section')
  return within(section)
}

const approved = memberView({ status: 'approved', decided_at: '2030-01-05T09:00:00Z' })

describe('App logs and errors section (E10.S2)', () => {
  it('shows why the deploy failed and what the crashing app printed', async () => {
    const { container } = renderTeam(approved, () => ({ body: diagnostics() }))
    const section = await logsSection()
    expect(await section.findByText(/Why the deploy of commit/)).toHaveTextContent(
      'Why the deploy of commit b4d0000 failed',
    )
    expect(section.getByText('Build and deploy')).toBeVisible()
    expect(section.getByLabelText("The end of the failed deploy's log")).toHaveTextContent(BROKEN)
    expect(section.getByText(/CrashLoopBackOff · restarted 3×/)).toBeVisible()
    const block = section.getByLabelText('App "web" in web-1, before it restarted')
    expect(block).toHaveTextContent('[removed]')
    expect(section.getByText(/Ask Claude Code/)).toBeVisible()
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('says when the log is still being fetched, and before any logs were read', async () => {
    renderTeam(approved, () => ({
      body: diagnostics({
        build: null,
        build_pending: true,
        app_logs: { collected_at: null, pods: [], logs: [], error: null },
      }),
    }))
    const section = await logsSection()
    expect(await section.findByText(/Fetching the deploy's log from GitHub/)).toBeVisible()
    expect(section.getByText(/appear here within a minute of it starting/)).toBeVisible()
  })

  it('shows a healthy app without a failure block', async () => {
    renderTeam(approved, () => ({
      body: diagnostics({
        state: 'live',
        latest: { ...failedDeploy(), status: 'succeeded' },
        build: null,
        app_logs: {
          collected_at: '2030-01-05T10:04:00Z',
          pods: [{ pod: 'web-1', phase: 'Running', ready: true, restarts: 0, reason: null }],
          logs: [],
          error: null,
        },
      }),
    }))
    const section = await logsSection()
    expect(await section.findByText('Running')).toBeVisible()
    expect(section.queryByText(/Why the deploy/)).toBeNull()
    expect(section.getByText(/hasn't printed anything lately/)).toBeVisible()
  })

  it('tells someone outside the team that only members see the logs', async () => {
    renderTeam(approved, () => problem(404, 'not_found'))
    const section = await logsSection()
    expect(await section.findByText("Only the team's members can see its logs.")).toBeVisible()
  })
})
