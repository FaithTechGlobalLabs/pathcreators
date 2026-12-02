import { screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { renderWithQuery } from '../../test/utils'
import { makeTeam } from '../teams/testing'

import { collectSections, teamPageSections, type TeamPageSectionProps } from './registry'
import { stubTeamOnly } from './testing'
import { TeamPage } from './TeamPage'

afterEach(() => {
  vi.unstubAllGlobals()
})

const Stub = ({ teamId }: TeamPageSectionProps) => <p>team {teamId}</p>

describe('team-page section registry', () => {
  it('discovers section files', () => {
    expect(teamPageSections.map((s) => s.id)).toContain('readiness')
  })

  it('sorts by order, then id', () => {
    const sections = collectSections({
      './sections/b.tsx': {
        section: { id: 'b', title: 'B', order: 10, tab: 'overview' as const, Component: Stub },
      },
      './sections/a.tsx': {
        section: { id: 'a', title: 'A', order: 10, tab: 'overview' as const, Component: Stub },
      },
      './sections/z.tsx': {
        section: { id: 'z', title: 'Z', order: 1, tab: 'overview' as const, Component: Stub },
      },
    })
    expect(sections.map((s) => s.id)).toEqual(['z', 'a', 'b'])
  })

  it('rejects duplicate ids', () => {
    const s = { id: 'x', title: 'X', order: 0, tab: 'overview' as const, Component: Stub }
    expect(() =>
      collectSections({ './sections/1.tsx': { section: s }, './sections/2.tsx': { section: s } }),
    ).toThrow(/used by/)
  })

  it('skips "_" helpers and warns about (but survives) a file without `section`', () => {
    const warn = vi.fn()
    const s = { id: 'ok', title: 'OK', order: 0, tab: 'overview' as const, Component: Stub }
    const sections = collectSections(
      {
        './sections/_shared.tsx': {},
        './sections/bad.tsx': {},
        './sections/ok.tsx': { section: s },
      },
      { warn },
    )
    expect(sections.map((x) => x.id)).toEqual(['ok'])
    expect(warn).toHaveBeenCalledOnce()
    expect(warn.mock.calls[0]?.[0]).toMatch(/bad\.tsx does not export `section`/)
  })

  it('passes the team id from the URL to each section', async () => {
    stubTeamOnly(makeTeam({ id: 't-42' }))
    renderWithQuery(
      <MemoryRouter initialEntries={['/teams/t-42']}>
        <Routes>
          <Route
            path="/teams/:teamId"
            element={
              <TeamPage
                sections={[
                  { id: 's', title: 'Stub', order: 0, tab: 'overview' as const, Component: Stub },
                ]}
              />
            }
          />
        </Routes>
      </MemoryRouter>,
    )
    expect(await screen.findByText('team t-42')).toBeInTheDocument()
  })

  it('hides a section whose `visible` says no, heading included', async () => {
    stubTeamOnly(makeTeam({ id: 't-42' }))
    const hidden = {
      id: 'h',
      title: 'Hidden',
      order: 1,
      tab: 'overview' as const,
      Component: Stub,
      visible: () => false,
    }
    renderWithQuery(
      <MemoryRouter initialEntries={['/teams/t-42']}>
        <Routes>
          <Route
            path="/teams/:teamId"
            element={
              <TeamPage
                sections={[
                  { id: 's', title: 'Shown', order: 0, tab: 'overview' as const, Component: Stub },
                  hidden,
                ]}
              />
            }
          />
        </Routes>
      </MemoryRouter>,
    )
    expect(await screen.findByRole('heading', { name: 'Shown' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Hidden' })).not.toBeInTheDocument()
  })
})
