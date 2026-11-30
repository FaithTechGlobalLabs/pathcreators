import { render, screen, within } from '@testing-library/react'
import { createMemoryRouter, Outlet, RouterProvider } from 'react-router'
import { describe, expect, it } from 'vitest'

import { axe } from '../../test/axe'
import { BuildStoryPage } from './BuildStoryPage'
import rawStats from './build-stats.json'
import { Credits } from './Credits'
import rawCredits from './credits.json'
import { creditsSchema, humanHours, type BuildStats, type Credit } from './data'
import { routes } from './routes'

const fixture: BuildStats = {
  generated_at: '2026-11-30T10:00:00Z',
  commit: 'abc1234',
  code: {
    languages: [
      { name: 'Python', product: 50000, test: 40000 },
      { name: 'TypeScript', product: 20000, test: 15000 },
      { name: 'SQL', product: 12, test: 0 },
    ],
    product_lines: 70012,
    test_lines: 55000,
    total_lines: 125012,
  },
  tests: {
    suites: [
      { id: 'backend', name: 'Backend', tool: 'pytest', count: 2000 },
      { id: 'frontend', name: 'Web app', tool: 'Vitest', count: 600 },
      { id: 'browser', name: 'Browser, desktop and phone', tool: 'Playwright', count: 300 },
      { id: 'cli', name: 'Creator CLI', tool: 'go test', count: 250 },
    ],
    total: 3150,
    test_files: 400,
  },
  effort: {
    estimate_days: 200,
    estimate_hours: 1600,
    planned_weeks: 15.9,
    planned_calendar_days: 112,
    first_commit_at: '2026-11-28T15:00:00Z',
    last_commit_at: '2026-11-30T09:00:00Z',
    elapsed_hours: 42,
    elapsed_days: 1.8,
    calendar_speedup: 60,
  },
  delivery: {
    commits: 190,
    stories_delivered: 50,
    stories_total: 52,
    epics_delivered: 13,
    epics_total: 14,
    languages_used: 3,
    security_findings_fixed: 20,
  },
}

const noHours: Credit[] = [
  {
    who: 'The hackathon team',
    role: 'Brainstorm',
    contribution: 'The first idea.',
    hours: null,
    link: null,
  },
  { who: '', role: 'Product owner', contribution: 'Directed the build.', hours: null },
  {
    who: 'AI agents (Claude)',
    role: 'Code, review and tests',
    contribution: 'Built the code.',
    hours: null,
    hours_from_stats: true,
  },
]

const withHours: Credit[] = noHours.map((credit) =>
  credit.role === 'Brainstorm'
    ? { ...credit, hours: 12 }
    : credit.role === 'Product owner'
      ? { ...credit, hours: 30.5 }
      : credit,
)

describe('BuildStoryPage', () => {
  it('shows the headline numbers from the stats', () => {
    render(<BuildStoryPage stats={fixture} credits={noHours} />)
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(
      'Planned for 16 weeks. Built in 1.8 days.',
    )
    const hero = screen.getByRole('region', { name: /Planned for 16 weeks/ })
    expect(within(hero).getByText('125,012')).toBeInTheDocument()
    expect(within(hero).getByText('3,150')).toBeInTheDocument()
    expect(within(hero).getByText('50 of 52')).toBeInTheDocument()
    expect(within(hero).getByText('≈60×')).toBeInTheDocument()
    expect(hero).toHaveTextContent('sooner than planned (calendar time)')
    expect(hero).toHaveTextContent('working in parallel under human direction')
  })

  it('compares calendar time only, in words', () => {
    render(<BuildStoryPage stats={fixture} credits={noHours} />)
    const estimate = screen.getByTestId('effort-estimate')
    expect(estimate).toHaveTextContent('1,600 engineer-hours')
    expect(estimate).toHaveTextContent('≈16 weeks for a team of engineers')
    const built = screen.getByTestId('effort-built')
    expect(built).toHaveTextContent('1.8 days elapsed')
    expect(built).toHaveTextContent('including pauses for usage limits and a machine handover')
    expect(
      screen.getByText(/sooner than planned \(calendar time\)/, { selector: 'span' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('figure')).toHaveAccessibleName(
      'Calendar time, drawn to scale: about 16 weeks (112 days) planned against 1.8 days elapsed.',
    )
  })

  it('never shows active hours or an effort-hours ratio', () => {
    const { container } = render(<BuildStoryPage stats={fixture} credits={noHours} />)
    expect(container).not.toHaveTextContent(/active hours|faster than estimated/i)
  })

  it('makes no speed claim when there is none to make', () => {
    render(
      <BuildStoryPage
        stats={{ ...fixture, effort: { ...fixture.effort, calendar_speedup: null } }}
        credits={noHours}
      />,
    )
    expect(screen.queryByText(/sooner than planned/)).toBeNull()
    // The hero shows the commit count in that cell instead.
    const hero = screen.getByRole('region', { name: /Planned for 16 weeks/ })
    expect(within(hero).getByText('190')).toBeInTheDocument()
  })

  it('breaks the code down by language and lists every test suite', () => {
    render(<BuildStoryPage stats={fixture} credits={noHours} />)
    const table = screen.getByRole('table', { name: /Lines of code by language/ })
    const python = within(table).getByRole('row', { name: /Python/ })
    expect(python).toHaveTextContent('50,000')
    expect(python).toHaveTextContent('40,000')
    expect(screen.getByTestId('suite-backend')).toHaveTextContent('2,000')
    expect(screen.getByTestId('suite-browser')).toHaveTextContent('Playwright')
    expect(screen.getByText(/3,150 automated tests in 400 test files/)).toBeInTheDocument()
  })

  it('carries the honest footnote', () => {
    render(<BuildStoryPage stats={fixture} credits={noHours} />)
    expect(
      screen.getByText(
        /AI agents built and reviewed the code under human direction. Real-world deployment and the pilot with people are still to come./,
      ),
    ).toBeInTheDocument()
    expect(screen.getByText(/from commit abc1234/)).toBeInTheDocument()
  })

  it('has no axe violations', async () => {
    const { container } = render(<BuildStoryPage stats={fixture} credits={withHours} />)
    expect(await axe(container)).toHaveNoViolations()
  })
})

describe('credits', () => {
  it('without hours: cards carry no numbers and no human hours bar is drawn', () => {
    render(<BuildStoryPage stats={fixture} credits={noHours} />)
    const section = screen.getByRole('region', { name: 'Before the first line of code' })
    expect(within(section).getAllByRole('listitem')).toHaveLength(3)
    expect(within(section).queryByTestId('credit-hours')).toBeNull()
    expect(within(section).queryByText(/\b0 hours/)).toBeNull()
    expect(screen.queryByTestId('effort-human')).toBeNull()
    expect(screen.getByRole('link', { name: /See who did what/ })).toHaveAttribute(
      'href',
      '#credits',
    )
  })

  it('with hours: shows each entry and the human total next to the plan and the clock', () => {
    render(<BuildStoryPage stats={fixture} credits={withHours} />)
    const hours = screen.getAllByTestId('credit-hours').map((el) => el.textContent)
    expect(hours).toEqual(['12 hours', '30.5 hours'])
    expect(screen.getByTestId('effort-human')).toHaveTextContent(
      'Human hours (brainstorm + direction)',
    )
    expect(screen.getByTestId('effort-human')).toHaveTextContent('42.5 hours')
    expect(screen.queryByRole('link', { name: /See who did what/ })).toBeNull()
  })

  it('an empty name shows the role, and the agents link to the plan against the clock', () => {
    render(<Credits credits={noHours} />)
    expect(screen.getByRole('heading', { level: 3, name: 'Product owner' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /see the plan against the clock/ })).toHaveAttribute(
      'href',
      '#effort',
    )
  })

  it('the section has no axe violations, with and without hours', async () => {
    for (const list of [noHours, withHours]) {
      const { container, unmount } = render(<Credits credits={list} />)
      expect(await axe(container)).toHaveNoViolations()
      unmount()
    }
  })

  it('humanHours leaves out the agents and never reports zero', () => {
    expect(humanHours(noHours)).toBeNull()
    expect(humanHours(withHours)).toBe(42.5)
    const agents: Credit = {
      who: 'Agents',
      role: 'Code',
      contribution: 'Built it.',
      hours: 5,
      hours_from_stats: true,
    }
    expect(humanHours([agents])).toBeNull()
  })
})

describe('credits.json', () => {
  it('matches the schema', () => {
    const parsed = creditsSchema.parse(rawCredits)
    expect(parsed.length).toBeGreaterThan(0)
    expect(parsed.filter((credit) => credit.hours_from_stats)).toHaveLength(1)
  })

  it('the schema refuses zero hours, guessed fields and multi-line text', () => {
    const base = { who: 'A', role: 'B', contribution: 'C', hours: null }
    expect(creditsSchema.safeParse([{ ...base, hours: 0 }]).success).toBe(false)
    expect(creditsSchema.safeParse([{ ...base, hours: -1 }]).success).toBe(false)
    expect(creditsSchema.safeParse([{ ...base, estimate: 3 }]).success).toBe(false)
    expect(creditsSchema.safeParse([{ ...base, contribution: 'one\ntwo' }]).success).toBe(false)
    expect(creditsSchema.safeParse([{ ...base, link: 'http://insecure.test' }]).success).toBe(false)
    expect(creditsSchema.safeParse([{ ...base, link: 'https://faithtech.com' }]).success).toBe(true)
  })
})

describe('build-stats.json', () => {
  const FORBIDDEN_KEYS =
    /^(title|titles|description|text|path|paths|file|files|email|author|authors|host|hostname|machine|secret|secrets|requirement|story|stories|adr|docs.*)$/i

  function walk(value: unknown, at: string, visit: (at: string, value: unknown) => void) {
    visit(at, value)
    if (Array.isArray(value)) {
      value.forEach((item, i) => {
        walk(item, `${at}[${i}]`, visit)
      })
    } else if (value && typeof value === 'object') {
      for (const [key, item] of Object.entries(value)) walk(item, `${at}.${key}`, visit)
    }
  }

  it('holds numbers and short labels only: no paths, emails or doc text', () => {
    const problems: string[] = []
    walk(rawStats, '$', (at, value) => {
      const key =
        at
          .split('.')
          .pop()
          ?.replace(/\[\d+\]$/, '') ?? ''
      if (FORBIDDEN_KEYS.test(key)) problems.push(`${at}: forbidden key`)
      if (typeof value === 'string') {
        if (/[/\\@]/.test(value)) problems.push(`${at}: looks like a path, URL or email`)
        if (value.length > 40) problems.push(`${at}: too long for a label`)
      }
    })
    expect(problems).toEqual([])
  })

  it('has the shape the page reads', () => {
    const stats: BuildStats = rawStats
    expect(stats.effort).not.toHaveProperty('active_hours')
    expect(stats.effort.planned_calendar_days).toBe(Math.round(stats.effort.planned_weeks) * 7)
    expect(stats.tests.suites.map((suite) => suite.id)).toEqual([
      'backend',
      'frontend',
      'browser',
      'cli',
    ])
    expect(stats.code.total_lines).toBe(stats.code.product_lines + stats.code.test_lines)
  })
})

describe('route', () => {
  it('is public at /how-this-was-built', () => {
    const page = routes.find((route) => route.path === 'how-this-was-built')
    expect(page).toBeDefined()
    expect(page?.handle).toBeUndefined()
  })

  it('sends the old /built-with-ai address there, keeping the section and replacing history', async () => {
    const router = createMemoryRouter([{ path: '/', element: <Outlet />, children: routes }], {
      initialEntries: ['/sign-in', '/built-with-ai?from=old#credits'],
      initialIndex: 1,
    })
    render(<RouterProvider router={router} />)
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent('Planned for')
    expect(router.state.location.pathname).toBe('/how-this-was-built')
    expect(router.state.location.hash).toBe('#credits')
    expect(router.state.location.search).toBe('?from=old')
    // Replaced, not pushed: Back goes to where the person came from, not to the old address.
    expect(router.state.historyAction).toBe('REPLACE')
  })
})
