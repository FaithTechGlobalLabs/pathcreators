import { expect, test, type Page } from '@playwright/test'

import {
  eventManagerSession,
  gotoReady,
  preparePage,
  scan,
  signedOutSession,
  THEME_STORAGE_KEY,
  THEMES,
} from './fixtures'
import { accountButton, isPhone, openAccountMenu, openNav } from './shell-helpers'

const adminSession = {
  ...eventManagerSession,
  user: {
    ...eventManagerSession.user,
    display_name: 'Rana Admin',
    roles: ['admin', 'event-manager', 'participant'],
  },
}

const HOUR = 3_600_000

/** A leader on a live, approved team, as GET /api/me/home answers. */
async function mockLeaderHome(page: Page) {
  const now = Date.now()
  const starts = new Date(now - 2 * HOUR).toISOString()
  const ends = new Date(now + 4 * HOUR).toISOString()
  await page.route('**/api/me/home', (route) =>
    route.fulfill({
      json: {
        role: 'leader',
        other_teams: 0,
        managed_events: null,
        team: {
          id: 'team-1',
          name: 'Lamplight',
          status: 'approved',
          my_role: 'leader',
          is_builder: true,
          event: {
            id: 'ev-1',
            name: 'Beirut Build Night',
            timezone: 'Asia/Beirut',
            starts_at: starts,
            ends_at: ends,
            window_opens_at: starts,
            window_closes_at: ends,
          },
          event_phase: 'live',
          my_intake: { status: 'complete', step: 4, steps: 4, next_field: null, editable: false },
          next_action: {
            kind: 'connect_creator',
            label: 'Connect Creator on your laptop',
            href: '/teams/team-1#section-install-claude',
          },
          status_strip: {
            deploy: {
              state: 'live',
              app_url: 'https://lamplight.beirut.apps.example.org',
              finished_at: new Date(now - HOUR).toISOString(),
            },
            environment: { state: 'ready', ready: true },
            ai: {
              status: 'near_limit',
              percent_used: 82,
              limiting: 'budget',
              limiting_label: "your team's AI budget",
              budget_percent_used: 82,
              message: 'Your team has used 82% of its AI budget.',
            },
            window: {
              state: 'open',
              opens_at: new Date(now - HOUR).toISOString(),
              closes_at: new Date(now + 3 * HOUR).toISOString(),
            },
          },
        },
      },
    }),
  )
}

/** A manager of one live event: 2 teams to approve, 1 open help request. */
async function mockManagerHome(page: Page) {
  const now = Date.now()
  const starts = new Date(now - 2 * HOUR).toISOString()
  const ends = new Date(now + 4 * HOUR).toISOString()
  await page.route('**/api/me/home', (route) =>
    route.fulfill({
      json: {
        role: 'manager',
        team: null,
        other_teams: 0,
        managed_events: [
          {
            id: 'ev-1',
            name: 'Beirut Build Night',
            timezone: 'Asia/Beirut',
            starts_at: starts,
            ends_at: ends,
            window_closes_at: ends,
            phase: 'live',
            status: 'open',
            counts: {
              teams: { pending: 2, approved: 3, rejected: 0, withdrawn: 0 },
              members: 12,
              builders: 5,
              attention: {
                pending_approvals: 2,
                open_help_requests: 1,
                unassigned_help_requests: 1,
                total: 3,
              },
            },
            href: '/events/ev-1',
          },
        ],
      },
    }),
  )
  await page.route('**/api/alerts/events/ev-1', (route) =>
    route.fulfill({ json: { event_id: 'ev-1', alerts: [] } }),
  )
}

test.describe('app shell', () => {
  test('dark is the default theme and the theme choice survives a reload', async ({ page }) => {
    await preparePage(page, 'dark', { session: signedOutSession })
    // No saved theme: the app's own default.
    await page.addInitScript(() => {
      localStorage.removeItem('pathcreators-theme')
    })
    await page.goto('/')
    await expect(page.locator('html')).toHaveClass(/\bdark\b/)
    const darkBg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor)
    expect(darkBg).toBe('rgb(0, 0, 0)')

    await page.getByRole('button', { name: 'Switch to light theme' }).click()
    await expect(page.locator('html')).toHaveClass(/\blight\b/)
    expect(await page.evaluate((key) => localStorage.getItem(key), THEME_STORAGE_KEY)).toBe('light')
  })

  test('signed in, the theme is in the account menu and is remembered', async ({
    page,
  }, testInfo) => {
    await preparePage(page, 'dark')
    await mockManagerHome(page)
    await gotoReady(page, '/', 'dark')
    const menu = await openAccountMenu(page, testInfo, 'Sam Event')
    await menu.getByRole('menuitemradio', { name: 'Light' }).click()
    await expect(page.locator('html')).toHaveClass(/\blight\b/)
    await page.reload()
    await expect(page.locator('html')).toHaveClass(/\blight\b/)
    const lightBg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor)
    expect(lightBg).toBe('rgb(250, 250, 250)')
  })

  test('the skip link is the first stop and moves focus to the main content', async ({ page }) => {
    await preparePage(page, 'dark')
    await mockManagerHome(page)
    await gotoReady(page, '/', 'dark')
    await page.keyboard.press('Tab')
    const skip = page.getByRole('link', { name: 'Skip to main content' })
    await expect(skip).toBeFocused()
    await expect(skip).toBeInViewport()
    await page.keyboard.press('Enter')
    await expect(page.getByRole('main')).toBeFocused()
  })

  for (const [theme, ring] of [
    ['dark', 'rgb(255, 245, 56)'],
    ['light', 'rgb(199, 80, 0)'],
  ] as const) {
    test(`focused controls show the ring token (${theme})`, async ({ page }) => {
      await preparePage(page, theme, { session: signedOutSession })
      await gotoReady(page, '/gallery', theme)
      // The wordmark is the second Tab stop, after the skip link.
      await page.keyboard.press('Tab')
      await page.keyboard.press('Tab')
      const wordmark = page.getByRole('link', { name: 'PathCreators', exact: true })
      await expect(wordmark).toBeFocused()
      expect(await wordmark.evaluate((el) => getComputedStyle(el).boxShadow)).toContain(ring)

      const button = page.getByRole('button', { name: 'Create repository' }).first()
      await button.focus()
      await page.keyboard.press('Shift+Tab')
      await page.keyboard.press('Tab')
      await expect(button).toBeFocused()
      expect(await button.evaluate((el) => getComputedStyle(el).boxShadow)).toMatch(/rgb\(/)
    })
  }

  test('the shell links back to Pathfinder', async ({ page }, testInfo) => {
    await preparePage(page, 'dark')
    await mockManagerHome(page)
    await gotoReady(page, '/', 'dark')
    await openNav(page, testInfo)
    await expect(page.getByRole('link', { name: 'Pathfinder', exact: true })).toHaveAttribute(
      'href',
      'https://pathfinder.faithtech.com',
    )
  })

  test('the layout fits the screen without sideways scrolling', async ({ page }) => {
    for (const session of [signedOutSession, eventManagerSession]) {
      await preparePage(page, 'dark', { session })
      await mockManagerHome(page)
      for (const path of ['/', '/gallery', '/no-such-page']) {
        await gotoReady(page, path, 'dark')
        const overflow = await page.evaluate(
          () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
        )
        expect(overflow, path).toBeLessThanOrEqual(0)
      }
    }
  })

  test('desktops show the sidebar, which collapses to a rail and stays so', async ({
    page,
  }, testInfo) => {
    test.skip(isPhone(testInfo), 'the sidebar is for wide screens')
    await preparePage(page, 'dark')
    await mockManagerHome(page)
    await gotoReady(page, '/', 'dark')
    await expect(page.getByRole('button', { name: 'Open menu' })).toBeHidden()
    const nav = page.getByRole('navigation', { name: 'Main' })
    await expect(nav.getByText('Manage')).toBeVisible()
    await page.getByRole('button', { name: 'Collapse sidebar' }).click()
    await expect(page.getByRole('button', { name: 'Expand sidebar' })).toBeVisible()
    await expect(nav.getByText('Manage')).toBeHidden()
    // Icons only, each still named; the label shows as a tooltip.
    const console = nav.getByRole('link', { name: 'Console' })
    await expect.poll(async () => (await console.boundingBox())?.width ?? 999).toBeLessThan(64)
    await page.reload()
    await expect(page.getByRole('button', { name: 'Expand sidebar' })).toBeVisible()
    await page.getByRole('button', { name: 'Expand sidebar' }).click()
    await expect(nav.getByText('Manage')).toBeVisible()
  })

  test('phones get a top bar whose menu opens the navigation in a sheet', async ({
    page,
  }, testInfo) => {
    test.skip(!isPhone(testInfo), 'the menu button is for phones')
    await preparePage(page, 'dark')
    await mockManagerHome(page)
    await gotoReady(page, '/', 'dark')
    const open = page.getByRole('button', { name: 'Open menu' })
    await expect(open).toHaveAttribute('aria-expanded', 'false')
    await open.click()
    const sheet = page.getByRole('dialog', { name: 'Menu' })
    await expect(sheet).toBeVisible()
    await expect(accountButton(page, 'Sam Event')).toBeVisible()
    await sheet.getByRole('link', { name: 'Events', exact: true }).click()
    await expect(page).toHaveURL(/\/events$/)
    await expect(sheet).toBeHidden()
    await open.click()
    await expect(sheet).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(sheet).toBeHidden()
    await expect(open).toBeFocused()
  })

  test('the status page reports the API, for admins', async ({ page }) => {
    await preparePage(page, 'light', { session: adminSession })
    await mockManagerHome(page)
    await gotoReady(page, '/status', 'light')
    await expect(page.getByRole('heading', { level: 1, name: 'System status' })).toBeVisible()
    await expect(page.getByTestId('health-status')).toHaveText('API: healthy · DB: connected')
  })

  test('the gallery is reachable but not linked in the production build', async ({ page }) => {
    await preparePage(page, 'dark', { session: adminSession })
    await mockManagerHome(page)
    await gotoReady(page, '/gallery', 'dark')
    await expect(page.getByRole('heading', { level: 1, name: 'Component gallery' })).toBeVisible()
    test.skip(Boolean(process.env.PC_E2E_BASE_URL), 'an external stack may be a dev build')
    await expect(page.getByRole('link', { name: 'Components' })).toHaveCount(0)
  })
})

test.describe('home', () => {
  test('signed out: the landing page says what this is and how to get in', async ({ page }) => {
    await preparePage(page, 'dark', { session: signedOutSession })
    await gotoReady(page, '/', 'dark')
    await expect(
      page.getByRole('heading', { level: 1, name: /Your build night toolbox/ }),
    ).toBeVisible()
    await expect(page.getByRole('heading', { name: 'How a build night goes' })).toBeVisible()
    await expect(page.getByRole('contentinfo')).toBeVisible()
    await page.getByRole('link', { name: 'Got an invite link? Open it' }).click()
    const field = page.getByRole('textbox', { name: 'Invite link' })
    await expect(field).toBeInViewport()
    await field.fill('http://127.0.0.1:1/somewhere')
    await page.getByRole('button', { name: 'Open invite link' }).click()
    await expect(page.getByRole('alert')).toContainText('isn’t a PathCreators invite link')
    await page.getByRole('main').getByRole('link', { name: 'Sign in' }).first().click()
    await expect(page.getByRole('heading', { name: 'Sign in to PathCreators' })).toBeVisible()
  })

  test('a leader sees their next step and their team at a glance', async ({ page }) => {
    await preparePage(page, 'dark', {
      session: {
        ...eventManagerSession,
        user: { ...eventManagerSession.user, display_name: 'Maya Leader', roles: ['participant'] },
      },
    })
    await mockLeaderHome(page)
    await gotoReady(page, '/', 'dark')
    await expect(page.getByRole('heading', { level: 1, name: /Maya$/ })).toBeVisible()
    await expect(
      page.getByTestId('next-step').getByRole('link', { name: 'Connect Creator on your laptop' }),
    ).toBeVisible()
    const strip = page.getByTestId('status-strip')
    await expect(strip.getByText('Live', { exact: true })).toBeVisible()
    await expect(strip.getByRole('meter')).toHaveAttribute('aria-valuenow', '82')
  })

  test('a manager sees their events and what needs them, with the console badge', async ({
    page,
  }, testInfo) => {
    await preparePage(page, 'dark')
    await mockManagerHome(page)
    await gotoReady(page, '/', 'dark')
    const events = page.getByTestId('managed-events')
    await expect(events.getByText('2 teams to approve')).toBeVisible()
    await expect(events.getByText('1 open help request')).toBeVisible()
    await expect(page.getByRole('link', { name: 'Create event' })).toBeVisible()
    const nav = await openNav(page, testInfo)
    await expect(nav.getByRole('link', { name: /^Console/ })).toContainText('3')
  })
})

test.describe('not found', () => {
  test('an unknown address gets a 404 with a way back', async ({ page }) => {
    await preparePage(page, 'light')
    await mockManagerHome(page)
    await gotoReady(page, '/no-such-page', 'light')
    await expect(page.getByRole('heading', { level: 1, name: 'Page not found' })).toBeVisible()
    await page.getByRole('link', { name: 'Go home' }).click()
    await expect(page).toHaveURL(/\/$/)
    await expect(page.getByTestId('managed-events')).toBeVisible()
  })
})

for (const theme of THEMES) {
  test(`landing, dashboard and 404 have no axe violations (${theme})`, async ({ page }) => {
    await preparePage(page, theme, { session: signedOutSession })
    await gotoReady(page, '/', theme)
    expect((await scan(page)).violations).toEqual([])
    await page.unrouteAll()
    await preparePage(page, theme)
    await mockManagerHome(page)
    for (const path of ['/', '/no-such-page']) {
      await gotoReady(page, path, theme)
      await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
      expect((await scan(page)).violations, path).toEqual([])
    }
  })
}
