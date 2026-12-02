import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { applyRouteGuards } from '../../../app/auth/guards'
import { callTo, CSRF, signedIn, stubApi, type Reply } from '../../../app/auth/testing'
import { axePage } from '../../../test/axe'
import type { MyHelpRequest, MyHelpRequests } from '../../help/api'
import type { TeamHelpRequest } from '../../help/team'
import type { Team } from '../../teams/api'
import { makeInvites, makeTeam, memberView } from '../../teams/testing'
import { teamPageSections } from '../registry'
import { routes } from '../routes'
import { section } from './get-help'

afterEach(() => {
  vi.unstubAllGlobals()
})

function makeRequest(overrides: Partial<TeamHelpRequest> = {}): TeamHelpRequest {
  return {
    id: 'r1',
    status: 'open',
    source: 'web',
    raised_by: { user_id: 'user-1', display_name: 'Maya Cohen' },
    mine: true,
    message: "We can't push to our repo.",
    created_at: '2030-03-10T18:05:00Z',
    updated_at: '2030-03-10T18:05:00Z',
    resolved_at: null,
    handled_by: null,
    note: null,
    ...overrides,
  }
}

/** A request of yours as `/mine` has it. */
function asMine(r: TeamHelpRequest, redactions = 0): MyHelpRequest {
  return {
    id: r.id,
    status: r.status,
    source: r.source,
    message: r.message,
    created_at: r.created_at,
    updated_at: r.updated_at,
    resolved_at: r.resolved_at,
    handled_by: r.handled_by,
    note: r.note,
    has_doctor_report: r.source === 'creator',
    redactions,
  }
}

function mine(requests: MyHelpRequest[], overrides: Partial<MyHelpRequests> = {}) {
  return { team_id: 'team-1', requests, can_ask: true, retry_after_seconds: null, ...overrides }
}

const MINE = '/api/help/teams/team-1/mine'
const TEAM_HELP = '/api/help/teams/team-1'
const COUNT = '/api/help/teams/team-1/count'

/** The team's list, its count and your own requests, all from the same requests. */
function helpRoutes(
  requests: () => TeamHelpRequest[],
  {
    redactions = {},
    ...overrides
  }: Partial<MyHelpRequests> & { redactions?: Record<string, number> } = {},
): Record<string, () => Reply> {
  const by = (status: TeamHelpRequest['status']) =>
    requests().filter((r) => r.status === status).length
  return {
    [`GET ${TEAM_HELP}`]: () => ({
      body: {
        team_id: 'team-1',
        counts: { open: by('open'), in_progress: by('in_progress'), resolved: by('resolved') },
        requests: requests(),
      },
    }),
    [`GET ${COUNT}`]: () => ({
      body: {
        team_id: 'team-1',
        open: by('open'),
        in_progress: by('in_progress'),
        unresolved: by('open') + by('in_progress'),
      },
    }),
    [`GET ${MINE}`]: () => ({
      body: mine(
        requests()
          .filter((r) => r.mine)
          .map((r) => asMine(r, redactions[r.id] ?? 0)),
        overrides,
      ),
    }),
  }
}

function renderTeam(team: Team, routesOverride: Record<string, (init?: RequestInit) => Reply>) {
  const mock = stubApi(signedIn({ id: team.my_user_id }), {
    'GET /api/teams/team-1': () => ({ body: team }),
    'GET /api/teams/team-1/invites': () => ({ body: makeInvites() }),
    ...routesOverride,
  })
  const router = createMemoryRouter(applyRouteGuards(routes, []), {
    initialEntries: ['/teams/team-1?tab=help'],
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

async function helpSection() {
  const heading = await screen.findByRole('heading', { name: 'Get help', level: 2 })
  const found = heading.closest('section')
  if (!found) throw new Error('no section')
  return within(found)
}

describe('Get help section (E11.S2)', () => {
  it('is registered for members of a team that is still on', () => {
    expect(teamPageSections.map((s) => s.id)).toContain('get-help')
    expect(section.visible?.(memberView())).toBe(true)
    expect(section.visible?.(makeTeam({ my_role: 'viewer' }))).toBe(false)
    expect(section.visible?.(memberView({ status: 'withdrawn' }))).toBe(false)
  })

  it('sends a request with a message and shows it as open', async () => {
    const user = userEvent.setup()
    let requests: TeamHelpRequest[] = []
    const { mock, container } = renderTeam(memberView({ status: 'approved' }), {
      ...helpRoutes(() => requests),
      'POST /api/help/teams/team-1': () => {
        requests = [makeRequest()]
        return {
          status: 201,
          body: { ...asMine(makeRequest()), team_id: 'team-1', team_page_url: '/x' },
        }
      },
    })
    const help = await helpSection()
    expect(help.getByText('creator doctor --send')).toBeVisible()
    expect(await axePage(container)).toHaveNoViolations()

    await user.type(help.getByLabelText(/What's wrong/), "  We can't push to our repo.  ")
    await user.click(help.getByRole('button', { name: 'Send to the organisers' }))

    expect(await help.findByText("Sent. Your event's organisers have your request.")).toBeVisible()
    // The POST among the reads of the team's list.
    const post = mock.mock.calls.findIndex(([, init]) => init?.method === 'POST')
    const sent = callTo(
      mock,
      TEAM_HELP,
      mock.mock.calls
        .slice(0, post)
        .filter(([url]) => typeof url === 'string' && url.split('?')[0] === TEAM_HELP).length,
    )
    expect(sent.body).toEqual({ message: "We can't push to our repo." })
    expect(sent.headers.get('X-CSRF-Token')).toBe(CSRF)
    const list = await help.findByRole('list', { name: "Your team's help requests" })
    expect(within(list).getByText('Open')).toBeVisible()
    expect(
      within(list).getByText("Your event's organisers have it. Nobody has picked it up yet."),
    ).toBeVisible()
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('shows who is on it, the resolution and the note', async () => {
    const { container } = renderTeam(memberView({ status: 'approved' }), {
      ...helpRoutes(
        () => [
          makeRequest({
            id: 'r2',
            status: 'resolved',
            source: 'creator',
            handled_by: { user_id: 'u-ruth', display_name: 'Ruth Manager' },
            note: 'The gateway was down for 5 minutes. Try again now.',
          }),
          makeRequest({
            status: 'in_progress',
            handled_by: { user_id: 'u-sam', display_name: 'Sam Manager' },
          }),
        ],
        { redactions: { r2: 1 } },
      ),
    })
    const help = await helpSection()
    const list = await help.findByRole('list', { name: "Your team's help requests" })
    expect(within(list).getByText('Ruth Manager marked it as resolved.')).toBeVisible()
    expect(within(list).getByText('A note from Ruth Manager:')).toBeVisible()
    expect(
      within(list).getByText('The gateway was down for 5 minutes. Try again now.'),
    ).toBeVisible()
    expect(within(list).getByText(/from Creator, with your check results/)).toBeVisible()
    expect(within(list).getByText(/looked like a password or key was removed/)).toBeVisible()
    expect(within(list).getByText('Sam Manager is looking at it.')).toBeVisible()
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('says why it is refused, and when you have asked too often', async () => {
    const user = userEvent.setup()
    const { unmount } = renderTeam(memberView({ status: 'approved' }), {
      ...helpRoutes(() => []),
      'POST /api/help/teams/team-1': () => ({
        status: 429,
        body: {
          detail: {
            code: 'too_many_requests',
            message: "You've sent several help requests in a short time.",
          },
        },
      }),
    })
    let help = await helpSection()
    await user.click(help.getByRole('button', { name: 'Send to the organisers' }))
    expect(await help.findByRole('alert')).toHaveTextContent('several help requests')
    unmount()

    renderTeam(memberView({ status: 'approved' }), {
      ...helpRoutes(() => [], { can_ask: false, retry_after_seconds: 600 }),
    })
    help = await helpSection()
    expect(await help.findByText(/Find an organiser in the room/)).toBeVisible()
    expect(help.queryByRole('button', { name: /Send to the organisers/ })).toBeNull()
  })

  it('the header’s Get help opens a drawer with the form, and counts open requests', async () => {
    const user = userEvent.setup()
    const { container } = renderTeam(memberView({ status: 'approved' }), {
      ...helpRoutes(() => [
        makeRequest(),
        makeRequest({ id: 'r3', status: 'resolved', resolved_at: '2030-03-10T19:00:00Z' }),
      ]),
    })
    // One still open: the button says so.
    const button = await screen.findByRole('button', { name: 'Get help 1 open' })
    await user.click(button)
    const drawer = await screen.findByRole('dialog', { name: 'Get help' })
    expect(within(drawer).getByLabelText(/What's wrong/)).toBeVisible()
    const list = await within(drawer).findByRole('list', { name: "Your team's help requests" })
    // Open first, then resolved, each with what happened to it.
    expect(
      within(list).getAllByRole('list', { name: 'What happened to this request' }),
    ).toHaveLength(2)
    expect(within(list).getAllByRole('listitem')[0]).toHaveTextContent('Open')
    expect((await axePage(container)).violations).toEqual([])
    await user.keyboard('{Escape}')
    await vi.waitFor(() => {
      expect(button).toHaveFocus()
    })
  })

  it('the leader sees the team’s requests, a teammate’s without their words', async () => {
    const { container } = renderTeam(makeTeam({ status: 'approved' }), {
      ...helpRoutes(() => [
        makeRequest({
          id: 'r4',
          mine: false,
          raised_by: { user_id: 'user-2', display_name: 'Daniel Saad' },
          message: null,
          source: 'creator',
        }),
        makeRequest({ id: 'r5', mine: false, status: 'in_progress', message: null }),
      ]),
    })
    // Both are the team's, so both count on the button.
    expect(await screen.findByRole('button', { name: 'Get help 2 open' })).toBeVisible()
    const help = await helpSection()
    const list = await help.findByRole('list', { name: "Your team's help requests" })
    expect(
      within(list).getByText(/Daniel Saad asked .* from Creator, with their check results/),
    ).toBeVisible()
    expect(within(list).getByText(/Maya Cohen asked/)).toBeVisible()
    expect(within(list).queryByText(/You wrote/)).toBeNull()
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('refuses a message that is too long before sending it', async () => {
    const user = userEvent.setup()
    const { mock } = renderTeam(memberView({ status: 'approved' }), {
      ...helpRoutes(() => []),
    })
    const help = await helpSection()
    const box = help.getByLabelText(/What's wrong/)
    await user.click(box)
    await user.paste('x'.repeat(2001))
    expect(help.getByText('Keep it under 2000 characters.')).toBeVisible()
    expect(help.getByRole('button', { name: 'Send to the organisers' })).toBeDisabled()
    expect(mock.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(false)
  })
})
