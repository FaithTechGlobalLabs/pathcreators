import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { applyRouteGuards } from '../../../app/auth/guards'
import { signedIn, stubApi, type Reply } from '../../../app/auth/testing'
import { axePage } from '../../../test/axe'
import type { Team } from '../../teams/api'
import { makeInvites, makeTeam, memberView } from '../../teams/testing'
import { routes } from '../routes'
import { MIRO_SANDBOX, miroUrl, type TeamBoard } from './_miro-board-api'

afterEach(() => {
  vi.unstubAllGlobals()
})

/** axe checks the iframe element (title, focus) but can't enter Miro's document in jsdom. */
const AXE_OPTIONS = { iframes: false }
const BOARD_ID = 'uXjVOD7DAx0='
const EMBED = `https://miro.com/app/live-embed/${BOARD_ID}/?embedAutoplay=true`
const VIEW = `https://miro.com/app/board/${BOARD_ID}/`

function makeBoard(overrides: Partial<TeamBoard> = {}): TeamBoard {
  return {
    team_id: 'team-1',
    status: 'ready',
    mode: 'board_per_team',
    message: 'Everyone on your team can open and edit this board. No Miro account needed.',
    view_link: VIEW,
    embed_url: EMBED,
    problem: null,
    can_replace: false,
    ...overrides,
  }
}

function renderTeam(team: Team, board: () => Reply) {
  const mock = stubApi(signedIn({ id: team.my_user_id }), {
    'GET /api/teams/team-1': () => ({ body: team }),
    'GET /api/teams/team-1/invites': () => ({ body: makeInvites() }),
    'GET /api/team-boards/team-1': board,
  })
  const router = createMemoryRouter(applyRouteGuards(routes, []), {
    initialEntries: ['/teams/team-1?tab=ideas'],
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

async function boardSection() {
  const heading = await screen.findByRole('heading', { name: 'Brainstorming board' })
  const section = heading.closest('section')
  if (!section) throw new Error('no section')
  return within(section)
}

const approved = memberView({ status: 'approved', decided_at: '2030-01-05T10:00:00Z' })

describe('Brainstorming board section (E08.S1)', () => {
  it("embeds the team's board for a member, with a sandboxed iframe and an Open in Miro link", async () => {
    const { container } = renderTeam(approved, () => ({ body: makeBoard() }))
    const section = await boardSection()
    const frame = await section.findByTitle("Lamplight's Miro board")
    expect(frame.tagName).toBe('IFRAME')
    expect(frame).toHaveAttribute('src', EMBED)
    expect(frame).toHaveAttribute('sandbox', MIRO_SANDBOX)
    expect(frame.getAttribute('sandbox')).not.toContain('allow-top-navigation')
    expect(frame).toHaveAttribute('allow', 'fullscreen; clipboard-read; clipboard-write')
    expect(frame).toHaveAttribute('referrerpolicy', 'strict-origin-when-cross-origin')
    const open = section.getByRole('link', {
      name: /^Open in Miro\s*\(opens in a new tab\)$/,
    })
    expect(open).toHaveAttribute('href', VIEW)
    expect(open).toHaveAttribute('target', '_blank')
    expect(open).toHaveAttribute('rel', 'noopener noreferrer')
    expect(section.getByText(/No Miro account needed/)).toBeVisible()
    expect(await axePage(container, AXE_OPTIONS)).toHaveNoViolations()
  })

  it('the leader can get a new board link; the old one stops working', async () => {
    const NEW = 'uXjVnewBoard='
    const leaderView = makeTeam({ status: 'approved', decided_at: '2030-01-05T10:00:00Z' })
    const { container, mock } = renderTeam(leaderView, () => ({
      body: makeBoard({ can_replace: true }),
    }))
    const section = await boardSection()
    const trigger = await section.findByRole('button', { name: 'Get a new board link' })
    expect(await axePage(container, AXE_OPTIONS)).toHaveNoViolations()
    mock.mockImplementationOnce(async () =>
      Promise.resolve(
        new Response(
          JSON.stringify(
            makeBoard({
              can_replace: true,
              embed_url: `https://miro.com/app/live-embed/${NEW}/?embedAutoplay=true`,
              view_link: `https://miro.com/app/board/${NEW}/`,
            }),
          ),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      ),
    )
    await userEvent.click(trigger)
    const dialog = await screen.findByRole('dialog', { name: 'Get a new board link?' })
    expect(within(dialog).getByText(/The old link stops working/)).toBeVisible()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Get a new link' }))
    expect(await section.findByTitle("Lamplight's Miro board")).toHaveAttribute(
      'src',
      `https://miro.com/app/live-embed/${NEW}/?embedAutoplay=true`,
    )
  })

  it('members other than the leader get no new-link button', async () => {
    renderTeam(approved, () => ({ body: makeBoard({ can_replace: false }) }))
    const section = await boardSection()
    await section.findByTitle("Lamplight's Miro board")
    expect(section.queryByRole('button', { name: 'Get a new board link' })).toBeNull()
  })

  it('says when a frame is on a shared board', async () => {
    renderTeam(approved, () => ({
      body: makeBoard({ mode: 'frame_per_team', embed_url: `${EMBED}&moveToWidget=345` }),
    }))
    const section = await boardSection()
    expect(
      await section.findByText(/every team can see and edit every other team's frame/),
    ).toBeVisible()
  })

  it('shows another team nothing: no iframe, no link', async () => {
    const { container } = renderTeam(makeTeam({ status: 'approved' }), () => ({
      status: 404,
      body: { detail: { code: 'not_found', message: "We can't find that team." } },
    }))
    const section = await boardSection()
    expect(await section.findByText("Only the team's members can see its board.")).toBeVisible()
    expect(container.querySelector('iframe')).toBeNull()
    expect(section.queryByRole('link', { name: /Open in Miro/ })).toBeNull()
  })

  it('a board being made says so and keeps looking', async () => {
    const { container } = renderTeam(approved, () => ({
      body: makeBoard({
        status: 'preparing',
        message: "We're making your team's Miro board. It usually takes a few seconds.",
        view_link: null,
        embed_url: null,
      }),
    }))
    const section = await boardSection()
    expect(await section.findByText(/We're making your team's Miro board/)).toHaveAttribute(
      'role',
      'status',
    )
    expect(container.querySelector('iframe')).toBeNull()
    expect(await axePage(container, AXE_OPTIONS)).toHaveNoViolations()
  })

  it('a pending team learns when the board comes', async () => {
    renderTeam(memberView(), () => ({
      body: makeBoard({
        status: 'waiting_for_approval',
        message: "Your team's Miro board appears here once an event manager approves the team.",
        view_link: null,
        embed_url: null,
      }),
    }))
    const section = await boardSection()
    expect(await section.findByText(/once an event manager approves the team/)).toBeVisible()
  })

  it('a failed board tells the event manager why, with no axe violations', async () => {
    const { container } = renderTeam(
      makeTeam({ status: 'approved', my_role: 'viewer', my_user_id: 'user-manager' }),
      () => ({
        body: makeBoard({
          status: 'failed',
          message: "We couldn't make your team's Miro board. Let your event manager know.",
          view_link: null,
          embed_url: null,
          problem: 'Miro had a server error (503)',
        }),
      }),
    )
    const section = await boardSection()
    expect(await section.findByText("Your team's Miro board isn't working.")).toBeVisible()
    expect(section.getByText('Miro had a server error (503)')).toBeVisible()
    expect(await axePage(container, AXE_OPTIONS)).toHaveNoViolations()
  })

  it('a board deleted or unshared in Miro shows our message, never Miro’s error page (#17)', async () => {
    const { container } = renderTeam(approved, () => ({
      body: makeBoard({
        status: 'failed',
        message:
          "Your team's Miro board isn't there any more: it was deleted or its link sharing was turned off in Miro. Let your event manager know, so a FaithTech admin can make a new one.",
        view_link: null,
        embed_url: null,
      }),
    }))
    const section = await boardSection()
    expect(await section.findByText("Your team's Miro board isn't working.")).toBeVisible()
    expect(section.getByText(/deleted or its link sharing was turned off/)).toBeVisible()
    expect(container.querySelector('iframe')).toBeNull()
  })

  it('Miro not set up yet', async () => {
    renderTeam(approved, () => ({
      body: makeBoard({
        status: 'not_set_up',
        message: "Miro boards aren't switched on yet.",
        view_link: null,
        embed_url: null,
      }),
    }))
    const section = await boardSection()
    expect(await section.findByText("Your team's board isn't ready yet.")).toBeVisible()
  })

  it('a load error can be retried', async () => {
    let calls = 0
    renderTeam(approved, () => {
      calls += 1
      return calls === 1
        ? { status: 409, body: { detail: { code: 'boom', message: 'boom' } } }
        : { body: makeBoard() }
    })
    const section = await boardSection()
    expect(await section.findByText("We couldn't load your team's Miro board.")).toBeVisible()
    await userEvent.click(section.getByRole('button', { name: 'Try again' }))
    expect(await section.findByTitle("Lamplight's Miro board")).toBeVisible()
  })

  it('never frames or links anything but Miro', async () => {
    const { container } = renderTeam(approved, () => ({
      body: makeBoard({ embed_url: 'https://evil.example/miro', view_link: 'javascript:alert(1)' }),
    }))
    const section = await boardSection()
    expect(await section.findByText("Your team's Miro board isn't working.")).toBeVisible()
    expect(container.querySelector('iframe')).toBeNull()
    expect(miroUrl('https://miro.com.evil.example/x')).toBeNull()
    expect(miroUrl('http://miro.com/app/board/x/')).toBeNull()
    expect(miroUrl(VIEW)).toBe(VIEW)
  })

  it('a withdrawn team has no board section', async () => {
    renderTeam(
      makeTeam({ status: 'withdrawn', members: [], withdrawn_at: '2030-01-05T10:00:00Z' }),
      () => ({
        body: makeBoard(),
      }),
    )
    expect(await screen.findByText('This team was withdrawn.')).toBeVisible()
    expect(screen.queryByRole('heading', { name: 'Brainstorming board' })).toBeNull()
  })
})
