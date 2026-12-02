import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axe } from '../../../test/axe'
import { renderWithQuery } from '../../../test/utils'
import type { Team } from '../../teams/api'
import { DANIEL, makeTeam, memberView } from '../../teams/testing'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'
import { stubTeamOnly } from '../testing'
import { TeamPage } from '../TeamPage'
import { phaseOf } from './phase'
import { SectionLink } from './SectionLink'

afterEach(() => {
  vi.unstubAllGlobals()
})

const Stub = ({ teamId }: TeamPageSectionProps) => <p>body for {teamId}</p>
const LinkToBoard = () => (
  <p>
    <SectionLink to="board" />
    <SectionLink to="missing">never shown</SectionLink>
  </p>
)

/** Shows the address, and changes it the way Back, Forward or a typed link would. */
const AddressTools = () => {
  const location = useLocation()
  const navigate = useNavigate()
  return (
    <p>
      <span data-testid="address">
        {location.search}
        {location.hash}
      </span>
      <button type="button" onClick={() => void navigate({ hash: '#section-help' })}>
        Jump to help
      </button>
      <button type="button" onClick={() => void navigate(-1)}>
        Back
      </button>
    </p>
  )
}

const SECTIONS: TeamPageSection[] = [
  { id: 'checklist', title: 'Your checklist', order: 0, tab: 'overview', Component: LinkToBoard },
  { id: 'members', title: 'Your team', order: 10, tab: 'team', Component: AddressTools },
  { id: 'code', title: 'Your code', order: 10, tab: 'build', Component: Stub },
  {
    id: 'board',
    title: 'Brainstorming board',
    linkLabel: 'Go to your team board',
    order: 10,
    tab: 'ideas',
    Component: AddressTools,
  },
  { id: 'help', title: 'Get help', order: 10, tab: 'help', Component: AddressTools },
]

function renderTeamPage(team: Team, path = '/teams/team-1') {
  stubTeamOnly(team)
  return renderWithQuery(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/teams/:teamId" element={<TeamPage sections={SECTIONS} />} />
      </Routes>
    </MemoryRouter>,
  )
}

/** Focus lands on the section's heading once its tab is showing (a moment after it opens). */
async function expectFocused(name: string) {
  const heading = await screen.findByRole('heading', { name, level: 2 })
  await waitFor(() => {
    expect(heading).toHaveFocus()
  })
}

async function tabNames() {
  const list = await screen.findByRole('tablist', { name: 'Team page' })
  return within(list)
    .getAllByRole('tab')
    .map((t) => t.textContent)
}

describe('team page layout', () => {
  it('orders the tabs for the leader, a builder and a participant', async () => {
    const view = renderTeamPage(makeTeam())
    expect(await tabNames()).toEqual(['Overview', 'Team', 'Build', 'Ideas', 'Help'])
    view.unmount()

    const builder = makeTeam({ my_user_id: DANIEL.user_id, my_role: 'member' })
    const second = renderTeamPage(builder)
    expect(await tabNames()).toEqual(['Overview', 'Build', 'Ideas', 'Team', 'Help'])
    second.unmount()

    renderTeamPage(memberView())
    expect(await tabNames()).toEqual(['Overview', 'Ideas', 'Team', 'Build', 'Help'])
  })

  it('shows one tab at a time, keeps it in the address, and has no axe violations', async () => {
    const user = userEvent.setup()
    const { container } = renderTeamPage(memberView(), '/teams/team-1?tab=build')
    expect(await screen.findByRole('tab', { name: 'Build', selected: true })).toBeVisible()
    expect(screen.getByRole('heading', { name: 'Your code', level: 2 })).toBeVisible()
    expect(screen.queryByRole('heading', { name: 'Your checklist' })).toBeNull()
    expect(await axe(container)).toHaveNoViolations()

    // Arrow keys move between tabs (WAI-ARIA tabs), and the address follows.
    screen.getByRole('tab', { name: 'Build' }).focus()
    await user.keyboard('{ArrowRight}')
    expect(screen.getByRole('tab', { name: 'Help' })).toHaveFocus()
    expect(await screen.findByRole('heading', { name: 'Get help', level: 2 })).toBeVisible()
    expect(screen.getByTestId('address')).toHaveTextContent('?tab=help')
    expect(screen.queryByRole('heading', { name: 'Your code' })).toBeNull()
  })

  it('an unknown or hidden tab in the address opens the Overview', async () => {
    renderTeamPage(memberView(), '/teams/team-1?tab=settings')
    expect(await screen.findByRole('tab', { name: 'Overview', selected: true })).toBeVisible()
    expect(screen.getByRole('heading', { name: 'Your checklist', level: 2 })).toBeVisible()
  })

  it('a link to a section on another tab opens that tab and moves focus to its heading', async () => {
    const user = userEvent.setup()
    renderTeamPage(memberView())
    await screen.findByRole('heading', { name: 'Your checklist', level: 2 })
    expect(screen.queryByText('never shown')).toBeNull()
    const link = screen.getByRole('link', { name: 'Go to your team board' })
    expect(link).toHaveAttribute('href', '?tab=ideas#section-board')
    await user.click(link)
    await expectFocused('Brainstorming board')
    expect(screen.getByRole('tab', { name: 'Ideas', selected: true })).toBeVisible()
    // The address records it, so Back and Forward work.
    expect(screen.getByTestId('address')).toHaveTextContent('?tab=ideas#section-board')
  })

  it('a change of address to a section (Back, Forward, a typed link) opens it', async () => {
    const user = userEvent.setup()
    renderTeamPage(memberView())
    await screen.findByRole('heading', { name: 'Your checklist', level: 2 })
    await user.click(screen.getByRole('link', { name: 'Go to your team board' }))
    await screen.findByRole('heading', { name: 'Brainstorming board', level: 2 })
    await user.click(screen.getByRole('button', { name: 'Jump to help' }))
    await expectFocused('Get help')
    expect(screen.getByRole('tab', { name: 'Help', selected: true })).toBeVisible()
  })

  it('follows a #section-… link from outside the page once it has loaded', async () => {
    renderTeamPage(memberView(), '/teams/team-1#section-help')
    await expectFocused('Get help')
    expect(screen.getByRole('tab', { name: 'Help', selected: true })).toBeVisible()
  })

  it('shows a page-shaped placeholder while the team loads, then the team', async () => {
    renderTeamPage(memberView())
    expect(screen.getByRole('heading', { name: 'Your team page', level: 1 })).toBeVisible()
    expect(screen.getByRole('status')).toHaveTextContent('Loading your team…')
    expect(await screen.findByRole('heading', { name: 'Lamplight', level: 1 })).toBeVisible()
    expect(screen.getByRole('navigation', { name: 'Breadcrumb' })).toBeInTheDocument()
  })
})

describe('where the event is (the header)', () => {
  const team = makeTeam()
  it('before, during and after the event, by the one shared rule', () => {
    expect(phaseOf(team, undefined, new Date('2030-03-01T00:00:00Z'))).toMatchObject({
      kind: 'upcoming',
      label: 'Upcoming',
      startsAt: team.event.starts_at,
    })
    expect(phaseOf(team, undefined, new Date('2030-03-10T18:00:00Z'))).toMatchObject({
      kind: 'live',
      label: 'Live',
      ai: 'AI open until Mon 11 Mar, 00:00',
    })
    expect(phaseOf(team, undefined, new Date('2030-03-11T00:00:00Z'))).toMatchObject({
      kind: 'ended',
      label: 'Ended',
      ai: 'AI closed',
    })
  })

  it('AI access is its own line: open early it never starts the event, closed early it never ends it', () => {
    const window = {
      team_id: 'team-1',
      event_name: 'Build Night Beirut',
      timezone: 'Asia/Beirut',
      opens_at: '2030-03-10T14:00:00Z',
      closes_at: '2030-03-10T20:00:00Z',
      closed_early: false,
      state: 'open' as const,
    }
    expect(phaseOf(team, window, new Date('2030-03-10T15:00:00Z'))).toEqual({
      kind: 'upcoming',
      status: 'pending',
      label: 'Upcoming',
      startsAt: team.event.starts_at,
      ai: 'AI open until 22:00',
      aiClosesAt: '2030-03-10T20:00:00Z',
    })
    const closed = { ...window, closes_at: '2030-03-10T17:00:00Z', state: 'closed' as const }
    expect(
      phaseOf(team, { ...closed, closed_early: true }, new Date('2030-03-10T18:00:00Z')),
    ).toMatchObject({ kind: 'live', label: 'Live', ai: 'AI closed early', aiClosesAt: null })
  })

  it('stays Live while AI access is extended past the end', () => {
    const window = {
      team_id: 'team-1',
      event_name: 'Build Night Beirut',
      timezone: 'Asia/Beirut',
      opens_at: '2030-03-10T16:00:00Z',
      closes_at: '2030-03-10T23:00:00Z',
      closed_early: false,
      state: 'open' as const,
    }
    expect(phaseOf(team, window, new Date('2030-03-10T22:30:00Z'))).toMatchObject({
      kind: 'live',
      ai: 'AI open until 01:00',
    })
  })
})
