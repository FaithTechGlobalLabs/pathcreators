import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axe } from '../../../test/axe'
import { renderWithQuery, stubFetch } from '../../../test/utils'
import type { Team } from '../../teams/api'
import { DANIEL, makeTeam, memberView } from '../../teams/testing'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'
import { TeamPage } from '../TeamPage'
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

/** Shows the address's hash, and changes it the way Back, Forward or a typed link would. */
const HashTools = () => {
  const location = useLocation()
  const navigate = useNavigate()
  return (
    <p>
      <span data-testid="hash">{location.hash}</span>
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
  { id: 'checklist', title: 'Your checklist', order: 0, group: 'start', Component: LinkToBoard },
  { id: 'members', title: 'Your team', order: 10, group: 'team', Component: Stub },
  { id: 'code', title: 'Your code', order: 10, group: 'build', Component: Stub },
  {
    id: 'board',
    title: 'Brainstorming board',
    linkLabel: 'Go to your team board',
    order: 10,
    group: 'ideas',
    Component: Stub,
  },
  { id: 'help', title: 'Get help', order: 10, group: 'help', Component: HashTools },
]

function renderTeamPage(team: Team, path = '/teams/team-1') {
  stubFetch(team)
  return renderWithQuery(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/teams/:teamId" element={<TeamPage sections={SECTIONS} />} />
      </Routes>
    </MemoryRouter>,
  )
}

async function sectionHeadings() {
  await screen.findByRole('heading', { name: 'Your checklist', level: 2 })
  return screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)
}

describe('team page layout', () => {
  it('orders the groups for the leader, a builder and a participant', async () => {
    const view = renderTeamPage(makeTeam())
    expect(await sectionHeadings()).toEqual([
      'Your checklist',
      'Your team',
      'Your code',
      'Brainstorming board',
      'Get help',
    ])
    view.unmount()

    const builder = makeTeam({ my_user_id: DANIEL.user_id, my_role: 'member' })
    const second = renderTeamPage(builder)
    expect(await sectionHeadings()).toEqual([
      'Your checklist',
      'Your code',
      'Brainstorming board',
      'Your team',
      'Get help',
    ])
    second.unmount()

    renderTeamPage(memberView())
    expect(await sectionHeadings()).toEqual([
      'Your checklist',
      'Brainstorming board',
      'Your team',
      'Your code',
      'Get help',
    ])
  })

  it('lists every section, grouped, under "On this page"', async () => {
    const { container } = renderTeamPage(memberView())
    await sectionHeadings()
    const [nav] = screen.getAllByRole('navigation', { name: 'On this page', hidden: true })
    const groups = within(nav as HTMLElement).getAllByRole('list', { hidden: true })
    expect(groups[1]).toHaveAccessibleName('Start here')
    expect(
      within(nav as HTMLElement)
        .getAllByRole('link', { hidden: true })
        .map((a) => a.textContent),
    ).toEqual(['Your checklist', 'Brainstorming board', 'Your team', 'Your code', 'Get help'])
    expect(await axe(container)).toHaveNoViolations()
  })

  it('a link to another section moves focus to its heading', async () => {
    const user = userEvent.setup()
    renderTeamPage(memberView())
    await sectionHeadings()
    expect(screen.queryByText('never shown')).toBeNull()
    const link = screen.getByRole('link', { name: 'Go to your team board' })
    expect(link).toHaveAttribute('href', '#section-board')
    await user.click(link)
    expect(screen.getByRole('heading', { name: 'Brainstorming board', level: 2 })).toHaveFocus()
    // The address records it, so Back and Forward work.
    expect(screen.getByTestId('hash')).toHaveTextContent('#section-board')
  })

  it('a change of address to a section (Back, Forward, a typed link) moves focus there', async () => {
    const user = userEvent.setup()
    renderTeamPage(memberView())
    await sectionHeadings()
    await user.click(screen.getByRole('link', { name: 'Go to your team board' }))
    await user.click(screen.getByRole('button', { name: 'Jump to help' }))
    expect(screen.getByRole('heading', { name: 'Get help', level: 2 })).toHaveFocus()
    await user.click(screen.getByRole('button', { name: 'Back' }))
    expect(screen.getByTestId('hash')).toHaveTextContent('#section-board')
    expect(screen.getByRole('heading', { name: 'Brainstorming board', level: 2 })).toHaveFocus()
  })

  it('follows a #section-… link from outside the page once it has loaded', async () => {
    renderTeamPage(memberView(), '/teams/team-1#section-help')
    await sectionHeadings()
    expect(screen.getByRole('heading', { name: 'Get help', level: 2 })).toHaveFocus()
  })
})
