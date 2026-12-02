import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { signedIn, stubApi, type Reply } from '../../../app/auth/testing'
import { axe } from '../../../test/axe'
import { Console } from '../Console'
import { consolePanels } from '../registry'
import type { IntakeSummary, Mix } from './_intake-summary-api'
import { panel } from './intake-summary'

afterEach(() => {
  vi.unstubAllGlobals()
})

const EVENT = '11111111-1111-4111-8111-111111111111'
const OTHER = '44444444-4444-4444-8444-444444444444'

function event(id = EVENT, name = 'Build Night Beirut', status = 'upcoming') {
  return {
    id,
    name,
    status,
    timezone: 'Asia/Beirut',
    starts_at: '2030-03-10T16:00:00Z',
    ends_at: '2030-03-10T22:00:00Z',
  }
}

const counts = (pairs: Record<string, number>) =>
  Object.entries(pairs).map(([key, count]) => ({ key, count }))

function mix(overrides: Partial<Mix> = {}): Mix {
  return {
    members: 4,
    builders: 2,
    participants: 2,
    status: { complete: 2, in_progress: 1, not_started: 1 },
    skill: counts({ never_built: 1, some_experience: 1, experienced: 1, not_answered: 1 }),
    roles: counts({ design: 1, front_end: 2, back_end: 1, content: 0, other: 0 }),
    device_family: counts({
      macos: 1,
      windows: 0,
      linux: 0,
      chromeos: 1,
      tablet: 0,
      none: 0,
      unknown: 0,
      not_answered: 2,
    }),
    device_support: counts({ supported: 1, unsupported: 1, unknown: 0, not_answered: 2 }),
    github: { verified: 1, unverified: 0, missing: 1 },
    flagged_members: 2,
    ...overrides,
  }
}

function summary(overrides: Partial<IntakeSummary> = {}): IntakeSummary {
  return {
    event_id: EVENT,
    event_name: 'Build Night Beirut',
    event_starts_at: '2030-03-10T16:00:00Z',
    event_timezone: 'Asia/Beirut',
    generated_at: '2030-03-05T10:00:00Z',
    totals: mix(),
    reminders: { days_before: [7, 2], enabled: true, next_at: '2030-03-08T16:00:00Z' },
    teams: [
      {
        team_id: 't-beacon',
        team_name: 'Beacon',
        team_status: 'approved',
        mix: mix({ members: 1, builders: 1, participants: 0, flagged_members: 0 }),
        flagged: [],
      },
      {
        team_id: 't-lamplight',
        team_name: 'Lamplight',
        team_status: 'pending',
        mix: mix({ members: 3, builders: 1, participants: 2 }),
        flagged: [
          {
            user_id: 'u-maya',
            display_name: 'Maya',
            is_builder: false,
            is_leader: false,
            status: 'not_started',
            missing: ['skill_level', 'roles'],
            flags: ['intake_incomplete'],
            device_support: null,
          },
          {
            user_id: 'u-daniel',
            display_name: 'Daniel',
            is_builder: true,
            is_leader: false,
            status: 'in_progress',
            missing: ['github_username'],
            flags: ['github_missing', 'device_unsupported', 'intake_incomplete'],
            device_support: 'unsupported',
          },
        ],
      },
    ],
    ...overrides,
  }
}

function renderConsole(routes: Record<string, () => Reply>) {
  const mock = stubApi(signedIn({ roles: ['event-manager'] }), {
    'GET /api/events': () => ({ body: [event()] }),
    ...routes,
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <Console panels={[panel]} />
    </QueryClientProvider>,
  )
  return { mock, ...view }
}

const summaryUrl = (id = EVENT) => `GET /api/intake-summary/events/${id}`

describe('the console overview: who is coming', () => {
  it('is the console section "Who is coming", registered through the console registry', () => {
    expect(panel).toMatchObject({ id: 'intake-summary', section: 'people' })
    expect(consolePanels.map((p) => p.id)).toContain('intake-summary')
  })

  it('flags the team member with no GitHub username, with the mix and totals', async () => {
    const { container } = renderConsole({ [summaryUrl()]: () => ({ body: summary() }) })
    expect(await screen.findByRole('heading', { name: 'Who needs a nudge' })).toBeVisible()
    expect(screen.getByText(/Reminders go out 7 and 2 days before/)).toBeVisible()

    const nudge = screen.getByRole('list', { name: 'People in Lamplight to nudge' })
    const daniel = within(nudge).getByRole('list', { name: 'What Daniel needs' })
    expect(within(daniel).getByText('No GitHub username')).toBeVisible()
    expect(within(daniel).getByText('Laptop not supported')).toBeVisible()
    expect(
      within(nudge).getByText(/Still to answer: experience, what they’d like to do/),
    ).toBeVisible()
    expect(screen.queryByRole('list', { name: 'People in Beacon to nudge' })).toBeNull()

    const totals = screen.getByText('Intakes done', { selector: 'dt' }).parentElement
    expect(totals).toHaveTextContent('2 of 4')
    const table = screen.getByRole('table', { name: 'Teams' })
    const lamplight = within(table).getByRole('row', { name: /Lamplight/ })
    expect(lamplight).toHaveTextContent('Waiting for approval')
    expect(screen.getByRole('progressbar', { name: 'Chromebook: 1 of 4' })).toBeInTheDocument()
    expect(
      screen.getByRole('progressbar', { name: 'Never built an app: 1 of 4' }),
    ).toBeInTheDocument()

    expect((await axe(container)).violations).toEqual([])
  })

  it('says when nothing needs chasing, and when no team has registered', async () => {
    const quiet = summary({
      totals: mix({ flagged_members: 0 }),
      teams: summary().teams.slice(0, 1),
    })
    const { unmount } = renderConsole({ [summaryUrl()]: () => ({ body: quiet }) })
    expect(await screen.findByText(/Everyone has finished their intake/)).toBeVisible()
    unmount()

    const empty = summary({ totals: mix({ members: 0 }), teams: [] })
    const { container } = renderConsole({ [summaryUrl()]: () => ({ body: empty }) })
    expect(await screen.findByRole('heading', { name: 'No teams yet' })).toBeVisible()
    expect((await axe(container)).violations).toEqual([])
  })

  it('switches between the events you manage', async () => {
    const user = userEvent.setup()
    renderConsole({
      'GET /api/events': () => ({
        body: [event(), event(OTHER, 'Build Night Amman', 'upcoming')],
      }),
      [summaryUrl()]: () => ({ body: summary() }),
      [summaryUrl(OTHER)]: () => ({
        body: summary({ event_id: OTHER, event_name: 'Build Night Amman', teams: [] }),
      }),
    })
    expect(await screen.findByText(/Build Night Beirut starts/)).toBeVisible()
    await user.click(screen.getByRole('button', { name: /^Event: Build Night Beirut/ }))
    await user.click(await screen.findByRole('menuitemradio', { name: /Build Night Amman/ }))
    expect(await screen.findByText(/Build Night Amman starts/)).toBeVisible()
  })

  it('explains a refusal in plain words and offers to try again', async () => {
    renderConsole({
      [summaryUrl()]: () => ({
        status: 403,
        body: { detail: { code: 'forbidden', message: 'nope' } },
      }),
    })
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Only this event's managers can see who is coming.",
    )
    expect(screen.getByRole('button', { name: 'Try again' })).toBeVisible()
  })

  it('tells someone who manages no events what to do', async () => {
    renderConsole({ 'GET /api/events': () => ({ body: [] }) })
    expect(
      await screen.findByRole('heading', { name: 'You don’t manage any events yet' }),
    ).toBeVisible()
  })
})
