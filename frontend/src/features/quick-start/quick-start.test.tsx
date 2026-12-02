import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'

import { axe } from '../../test/axe'
import { SectionsOnPage } from '../team-page/layout/sectionNav'
import { quickStart } from './content'
import { QuickStart } from './QuickStart'

function renderQuickStart(
  who: { isBuilder: boolean; isLeader?: boolean; unavailable?: string[] },
  onPage: [string, string][] = [],
) {
  const sections = new Map(
    onPage.map(([id, linkLabel]) => [id, { title: id, linkLabel, tab: 'ideas' as const }]),
  )
  return render(
    <MemoryRouter>
      <SectionsOnPage value={sections}>
        <QuickStart {...who} />
      </SectionsOnPage>
    </MemoryRouter>,
  )
}

function card(name: RegExp) {
  return within(screen.getByRole('heading', { name }).closest('li') as HTMLElement)
}

describe('quick-start', () => {
  it('explains every tool: what it is, why, and what to do now', async () => {
    const { container } = renderQuickStart({ isBuilder: true })
    const tools = within(screen.getByRole('list', { name: 'Your tools' })).getAllByRole('heading', {
      level: 3,
    })
    expect(tools.map((h) => h.textContent)).toEqual([
      'Creator (runs Claude Code)',
      'Your team’s repository (on GitHub)',
      'Your live app',
      'Your database',
      'Miro (your team board)',
      'Design inspiration',
      'Your AI budget',
      'Getting help',
    ])
    for (const tool of quickStart.tools) {
      expect(screen.getByText(tool.what)).toBeVisible()
      expect(screen.getByText(tool.why)).toBeVisible()
    }
    expect(card(/Creator/).getByText(/Install Creator: copy one line/)).toBeVisible()
    expect(await axe(container)).toHaveNoViolations()
  })

  it('tells participants and the leader what is theirs to do', () => {
    renderQuickStart({ isBuilder: false })
    expect(card(/Creator/).getByText(/Your builders run it/)).toBeVisible()
    expect(card(/repository/).getByText(/Your team leader creates it/)).toBeVisible()
  })

  it('the leader creates the repository', () => {
    renderQuickStart({ isBuilder: false, isLeader: true })
    expect(card(/repository/).getByText(/one click, and everyone is invited/)).toBeVisible()
  })

  it('says what to do with a tool only when it is switched on (never “coming soon”)', () => {
    const { unmount } = renderQuickStart({ isBuilder: true })
    expect(card(/Design inspiration/).getByText(/Search for a screen like/)).toBeVisible()
    unmount()
    renderQuickStart({ isBuilder: true, unavailable: ['inspiration'] })
    expect(card(/Design inspiration/).getByText(/it isn’t switched on for your team/)).toBeVisible()
  })

  it('links only to sections on this person’s page', () => {
    renderQuickStart({ isBuilder: false }, [
      ['miro-board', 'Go to your team board'],
      ['get-help', 'Go to Get help'],
    ])
    expect(card(/Miro/).getByRole('link', { name: 'Go to your team board' })).toHaveAttribute(
      'href',
      '?tab=ideas#section-miro-board',
    )
    expect(card(/Creator/).queryByRole('link')).toBeNull()
  })

  it('keeps to the voice guide: no jargon from its “avoid” list, Creator runs Claude Code', () => {
    // What people read (not the ids and section names).
    const { tools, ...page } = quickStart
    const words = JSON.stringify([
      page,
      tools.map((t) => [
        t.name,
        t.what,
        t.why,
        t.doNow,
        t.doNowParticipant,
        t.doNowLeader,
        t.doNowUnavailable,
      ]),
    ]).toLowerCase()
    for (const avoid of ['provision', 'namespace', 'deploy', 'token', 'quota', 'oops', '!']) {
      expect(words).not.toContain(avoid)
    }
    expect(words).toContain('runs claude code')
    expect(words).not.toContain('powered by')
  })
})
