import { expect, test, type Page } from '@playwright/test'

import { eventManagerSession, gotoReady, preparePage, scan, THEMES } from './fixtures'
import { openNav } from './shell-helpers'

/**
 * Event screens (E04.S2.T4) with the API answered by the test: axe in both themes at desktop and
 * phone size, the form's checks, and the capacity warning. The live demo against a running stack
 * is events-demo.spec.ts.
 */

const capacityOver = {
  status: 'warning',
  source: 'settings',
  peak_factor: 2,
  overlapping_events: 0,
  checks: [
    {
      service: 'ai',
      measure: 'tokens_per_hour',
      label: 'AI tokens per hour',
      expected: 400_000_000,
      available: 55_000_000,
      percent: 728,
      status: 'over',
    },
    {
      service: 'ai',
      measure: 'concurrent_builders',
      label: 'Builders using AI at the same time',
      expected: 1200,
      available: 100,
      percent: 1200,
      status: 'over',
    },
    {
      service: 'design',
      measure: 'requests_per_hour',
      label: 'Design searches per hour (Mobbin)',
      expected: 40_000,
      available: 5_500,
      percent: 728,
      status: 'over',
    },
  ],
}

const event = {
  id: 'ev-1',
  name: 'Build Night Beirut',
  timezone: 'Asia/Beirut',
  starts_at: '2030-03-10T16:00:00Z',
  ends_at: '2030-03-10T22:00:00Z',
  build_starts_at: '2030-03-10T16:30:00Z',
  window_opens_at: '2030-03-10T16:00:00Z',
  window_closes_at: '2030-03-10T21:30:00Z',
  max_teams: 200,
  max_team_size: 6,
  default_quotas: { ai_tokens: 2_000_000, ai_requests: 2_000, design_requests: 200 },
  spend_cap_usd: 50,
  status: 'upcoming',
  locked_fields: [],
  capacity: capacityOver,
  // E13.S3: a team's fixed costs from set-up to teardown, and the AI budget the cap leaves.
  spend: {
    window_hours: 5.5,
    hosting_hours: 413.5,
    database_hours: 797.5,
    fixed_per_team: {
      hosting_usd: 4.5996,
      database_usd: 3.4179,
      ci_usd: 0.96,
      design_usd: 0,
      total_usd: 8.9775,
    },
    ai_budget_per_team_usd: 41.0225,
    min_ai_budget_usd: 1,
    minimum_cap_usd: 10,
    within_cap: true,
    prices_frozen: false,
    estimate: true,
  },
  // Matches `teams` below: two waiting, one approved, nine people.
  counts: {
    teams: { pending: 2, approved: 1, rejected: 0, withdrawn: 0 },
    members: 9,
    builders: 6,
    attention: {
      pending_approvals: 2,
      open_help_requests: 1,
      unassigned_help_requests: 1,
      total: 3,
    },
  },
  created_at: '2030-01-01T00:00:00Z',
  updated_at: '2030-01-01T00:00:00Z',
}

const team = (id: string, name: string, extra: object = {}) => ({
  id,
  name,
  status: 'pending',
  leader_name: 'Lina Haddad',
  members: 3,
  builders: 2,
  auto_approved: false,
  created_at: '2030-01-02T10:00:00Z',
  decided_at: null,
  decided_by_name: null,
  decision_reason: null,
  withdrawn_at: null,
  ...extra,
})

const teams = {
  event_id: 'ev-1',
  approved: 1,
  pending: 2,
  max_teams: 200,
  auto_approve_teams: false,
  decisions_open: true,
  teams: [
    team('team-1', 'Lamplight'),
    team('team-2', 'Mercy Map', { leader_name: 'Elias Saab' }),
    team('team-3', 'Bridge Words', {
      status: 'approved',
      decided_at: '2030-01-03T10:00:00Z',
      decided_by_name: 'Sam Event',
    }),
  ],
}

async function mockEvents(page: Page) {
  await page.route('**/api/events/defaults', (route) =>
    route.fulfill({ json: { timezone: 'Asia/Beirut' } }),
  )
  await page.route('**/api/events', (route) =>
    route.request().method() === 'POST'
      ? route.fulfill({ status: 201, json: event })
      : route.fulfill({ json: [event] }),
  )
  await page.route('**/api/events/ev-1', (route) => route.fulfill({ json: event }))
  await page.route('**/api/teams/events/ev-1', (route) => route.fulfill({ json: teams }))
  await page.route('**/api/events/ev-1/access', (route) =>
    route.fulfill({ json: { event_id: 'ev-1', teams: [], off_team: [] } }),
  )
}

/** No part of the page scrolls sideways. */
async function expectNoSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  )
  expect(overflow).toBeLessThanOrEqual(0)
}

for (const theme of THEMES) {
  test.describe(`event screens, ${theme} theme`, () => {
    test('the events list: no axe violations', async ({ page }) => {
      await preparePage(page, theme)
      await mockEvents(page)
      await gotoReady(page, '/events', theme)
      await expect(
        page.getByRole('link', { name: 'Build Night Beirut' }).filter({ visible: true }),
      ).toBeVisible()
      await expect(page.getByText('Over capacity').filter({ visible: true })).toBeVisible()
      await expect(page.getByRole('radio', { name: /Upcoming/ })).toHaveAttribute(
        'aria-checked',
        'true',
      )
      expect((await scan(page)).violations).toEqual([])
      await expectNoSidewaysScroll(page)
    })

    test('the form with its checks showing: no axe violations', async ({ page }) => {
      await preparePage(page, theme)
      await mockEvents(page)
      await gotoReady(page, '/events/new', theme)
      await page.getByRole('textbox', { name: /Event name/ }).fill('Build Night Beirut')
      await page.getByLabel(/^Starts/).fill('2030-03-10T18:00')
      await page.getByLabel(/^Ends/).fill('2030-03-10T17:00')
      await page.getByRole('button', { name: 'Create event' }).click()
      const summary = page.getByRole('group', { name: /Not quite ready/ })
      await expect(summary).toBeFocused()
      // The summary links to the field; following it puts focus there.
      await summary.getByRole('link', { name: 'The event has to end after it starts.' }).click()
      await expect(page.getByLabel(/^Ends/)).toBeFocused()
      expect((await scan(page)).violations).toEqual([])
      await expectNoSidewaysScroll(page)
    })

    test('an event over capacity: warning shown, no axe violations', async ({ page }) => {
      await preparePage(page, theme)
      await mockEvents(page)
      await gotoReady(page, '/events/ev-1', theme)
      await expect(page.getByTestId('capacity-note')).toBeVisible()
      // Teams first: those waiting, each with Approve and Reject in reach.
      await expect(page.getByRole('button', { name: 'Approve Lamplight' })).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
      await expectNoSidewaysScroll(page)
      await page.getByRole('tab', { name: 'Budget' }).click()
      const warning = page.getByTestId('capacity-warning')
      await expect(warning).toContainText('may need more than our AI and design accounts')
      await expect(warning).toContainText('1,200 needed, 100 available')
      expect((await scan(page)).violations).toEqual([])
    })
  })
}

test('creating an event shows it with the capacity warning', async ({ page }) => {
  await preparePage(page, 'light')
  await mockEvents(page)
  await gotoReady(page, '/events/new', 'light')
  await page.getByRole('textbox', { name: /Event name/ }).fill('Build Night Beirut')
  await expect(page.getByLabel(/^Time zone/)).toHaveValue('Asia/Beirut')
  await page.getByLabel(/^Starts/).fill('2030-03-10T18:00')
  await page.getByLabel(/^Building starts/).fill('2030-03-10T18:30')
  await page.getByLabel(/^Ends/).fill('2030-03-11T00:00')
  await page.getByLabel(/^AI access opens/).fill('2030-03-10T18:00')
  await page.getByLabel(/^AI access closes/).fill('2030-03-10T23:30')
  await page.getByLabel(/^Most teams/).fill('200')
  const request = page.waitForRequest(
    (r) => r.url().endsWith('/api/events') && r.method() === 'POST',
  )
  await page.getByRole('button', { name: 'Create event' }).click()
  expect((await request).postDataJSON()).toMatchObject({
    max_teams: 200,
    spend_cap_usd: 50,
    timezone: 'Asia/Beirut',
    starts_at: '2030-03-10T16:00:00.000Z',
  })
  await expect(page).toHaveURL(/\/events\/ev-1$/)
  await expect(page.getByText('Event created')).toBeVisible()
  await expect(page.getByTestId('capacity-note')).toBeVisible()
})

test('phone: a manager approves a waiting team from its card (E-01)', async ({
  page,
}, testInfo) => {
  test.skip(testInfo.project.name !== 'phone', 'the card layout is for phones')
  await preparePage(page, 'dark')
  await mockEvents(page)
  let approved: unknown = null
  await page.route('**/api/teams/team-1/approve', async (route) => {
    approved = route.request().postDataJSON()
    await route.fulfill({ json: { ...teams.teams[0], status: 'approved' } })
  })
  await gotoReady(page, '/events/ev-1', 'dark')
  const card = page.getByTestId('team-row-team-1')
  const approve = card.getByRole('button', { name: 'Approve Lamplight' })
  const reject = card.getByRole('button', { name: 'Reject Lamplight' })
  // Both fully on screen and big enough to tap, no sideways scrolling to reach them.
  await approve.scrollIntoViewIfNeeded()
  await expect(approve).toBeInViewport({ ratio: 1 })
  await expect(reject).toBeInViewport({ ratio: 1 })
  const box = await approve.boundingBox()
  expect(box?.height).toBeGreaterThanOrEqual(44)
  await expectNoSidewaysScroll(page)
  await approve.tap()
  const dialog = page.getByRole('dialog', { name: 'Approve Lamplight?' })
  await expect(dialog).toBeVisible()
  expect((await scan(page)).violations).toEqual([])
  await dialog.getByRole('button', { name: 'Approve team' }).tap()
  await expect(
    page.getByText("Lamplight is approved. We've emailed the team leader."),
  ).toBeVisible()
  expect(approved).toEqual({ reason: null })
})

test('participants have no Events link and cannot open the page', async ({ page }, testInfo) => {
  await preparePage(page, 'dark', {
    session: {
      ...eventManagerSession,
      user: { ...eventManagerSession.user, roles: ['participant'] },
    },
  })
  await gotoReady(page, '/', 'dark')
  const nav = await openNav(page, testInfo)
  await expect(nav.getByRole('link', { name: 'Home' })).toBeVisible()
  await expect(nav.getByRole('link', { name: 'Events' })).toHaveCount(0)
  await page.goto('/events')
  await expect(page.getByRole('heading', { name: "You can't open this page" })).toBeVisible()
})
