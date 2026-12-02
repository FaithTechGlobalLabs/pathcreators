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
  created_at: '2030-01-01T00:00:00Z',
  updated_at: '2030-01-01T00:00:00Z',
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
      expect((await scan(page)).violations).toEqual([])
    })

    test('the form with its checks showing: no axe violations', async ({ page }) => {
      await preparePage(page, theme)
      await mockEvents(page)
      await gotoReady(page, '/events/new', theme)
      await page.getByRole('textbox', { name: /Event name/ }).fill('Build Night Beirut')
      await page.getByLabel(/^Starts/).fill('2030-03-10T18:00')
      await page.getByLabel(/^Ends/).fill('2030-03-10T17:00')
      await page.getByRole('button', { name: 'Create event' }).click()
      await expect(page.getByText(/Not quite ready/)).toBeVisible()
      await expect(page.getByText('The event has to end after it starts.')).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
    })

    test('an event over capacity: warning shown, no axe violations', async ({ page }) => {
      await preparePage(page, theme)
      await mockEvents(page)
      await gotoReady(page, '/events/ev-1', theme)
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
  await expect(page.getByText('Event created.')).toBeVisible()
  await expect(page.getByTestId('capacity-warning')).toBeVisible()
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
