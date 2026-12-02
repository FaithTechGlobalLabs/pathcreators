import { expect, test, type Page, type Route } from '@playwright/test'

import { eventManagerSession, gotoReady, preparePage, scan, THEMES } from './fixtures'

/**
 * E10.S3 on the production build, with the API answered by the test (like team-page.spec.ts):
 * a participant searches "donation flow" in "Design inspiration" (the team page's Ideas tab), sees Mobbin
 * results (images from Mobbin's own host, credited), searches until the team's design quota is
 * used up and reaches the quota message. Every state is scanned with axe in both themes, at
 * desktop and phone size, with no horizontal scrolling. The same demo against a real stack and
 * the fake Mobbin is inspiration-demo.spec.ts; the API side is
 * backend/tests/db/test_inspiration.py.
 */

const ME = eventManagerSession.user.id
const EVENT = '11111111-1111-4111-8111-111111111111'
const MOBBIN_IMAGES = 'https://cdn.mobbin.com/e2e/'
// A 1x1 PNG, served for Mobbin's image host so nothing leaves the machine.
const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGD4DwABBAEAwS2OUAAAAABJRU5ErkJggg==',
  'base64',
)

const team = {
  id: 'team-1',
  name: 'Lamplight',
  status: 'approved',
  event: {
    id: EVENT,
    name: 'Build Night Beirut',
    timezone: 'Asia/Beirut',
    starts_at: '2030-03-10T16:00:00Z',
    ends_at: '2030-03-10T22:00:00Z',
    max_team_size: 6,
  },
  leader_user_id: 'u-lina',
  members: [
    {
      user_id: 'u-lina',
      display_name: 'Lina Haddad',
      role: 'leader',
      is_builder: false,
      joined_at: '2030-01-02T10:00:00Z',
    },
    {
      user_id: ME,
      display_name: 'Maya Khoury',
      role: 'member',
      is_builder: false,
      joined_at: '2030-01-02T10:00:00Z',
    },
  ],
  my_user_id: ME,
  my_role: 'member',
  decided_at: '2030-01-05T10:00:00Z',
  permissions: { manage: false, edit_own_flag: true, leave: true, changes_open: true },
  created_at: '2030-01-01T10:00:00Z',
  withdrawn_at: null,
}

interface Quota {
  used: number
  limit: number
}

function status(q: Quota, state?: string, message?: string | null) {
  const left = Math.max(0, q.limit - q.used)
  return {
    team_id: 'team-1',
    state: state ?? (left > 0 ? 'ready' : 'quota_reached'),
    message:
      message ??
      (left > 0
        ? null
        : `Design quota reached. Your team has used all ${String(q.limit)} of its design searches for this event.`),
    searches_used: q.used,
    searches_limit: q.limit,
    searches_left: left,
  }
}

function results(query: string, kind: string, q: Quota) {
  const noun = kind === 'flow' ? 'flow' : 'screen'
  const apps = ['Kindred', 'Harvest', 'Lumen Pay', 'Pebble', 'Tidy', 'Northwind Shop']
  return {
    team_id: 'team-1',
    query,
    kind,
    platform: 'web',
    searches_used: q.used,
    searches_limit: q.limit,
    searches_left: Math.max(0, q.limit - q.used),
    results: apps.map((app, i) => ({
      id: `${noun}-${String(i)}`,
      title: `${query.replace(/\b\w/g, (c) => c.toUpperCase())} ${noun} ${String(i + 1)}`,
      app,
      platform: 'web',
      image_url: `${MOBBIN_IMAGES}${noun}-${String(i)}.png`,
      link: `https://mobbin.com/${noun}s/${noun}-${String(i)}`,
      screens: kind === 'flow' ? 3 + i : null,
    })),
  }
}

/** The team page with only what it needs; every other section's API answers 404. */
async function mockTeam(page: Page) {
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/health' || path === '/api/auth/session') return route.fallback()
    return route.fulfill({ status: 404, json: { detail: { code: 'not_found', message: 'none' } } })
  })
  await page.route('**/api/teams/team-1', (route) => route.fulfill({ json: team }))
  await page.route(`${MOBBIN_IMAGES}**`, (route) =>
    route.fulfill({ body: PNG, contentType: 'image/png' }),
  )
}

/** The design gateway, as the API answers for the team page: one shared quota. */
async function mockInspiration(page: Page, quota: Quota, searched: string[] = []) {
  await page.route('**/api/inspiration/teams/team-1', (route) =>
    route.fulfill({ json: status(quota), headers: { 'Cache-Control': 'no-store' } }),
  )
  await page.route('**/api/inspiration/teams/team-1/search', async (route: Route) => {
    const body = route.request().postDataJSON() as { query: string; kind: string }
    searched.push(body.query)
    if (quota.used >= quota.limit) {
      return route.fulfill({
        status: 429,
        json: { detail: { code: 'design_quota', message: status(quota).message } },
      })
    }
    quota.used += 1
    return route.fulfill({ json: results(body.query, body.kind, quota) })
  })
}

async function section(page: Page) {
  const heading = page.getByRole('heading', { name: 'Design inspiration', level: 2 })
  await expect(heading).toBeVisible()
  return page.locator('section').filter({ has: heading })
}

async function noSideways(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  )
  expect(overflow).toBeLessThanOrEqual(0)
}

for (const theme of THEMES) {
  test(`${theme} theme: a participant searches "donation flow", then reaches the quota message`, async ({
    page,
  }) => {
    await preparePage(page, theme)
    await mockTeam(page)
    const quota = { used: 1, limit: 3 }
    const searched: string[] = []
    await mockInspiration(page, quota, searched)
    await gotoReady(page, '/teams/team-1?tab=ideas', theme)

    const box = await section(page)
    await expect(box.getByText('2 of 3 design searches left for your team.')).toBeVisible()
    expect((await scan(page)).violations).toEqual([])

    const input = box.getByLabel('What are you designing?')
    await box.getByLabel('Flows (several steps)').check()
    await input.fill('donation flow')
    await input.press('Enter') // by keyboard: focus stays in the box, the result is announced
    await expect(box.getByTestId('inspiration-announce')).toHaveText('6 flows for “donation flow”')
    await expect(input).toBeFocused()

    const list = box.getByRole('list', { name: 'Mobbin flows for “donation flow”' })
    await expect(list.getByRole('listitem')).toHaveCount(6)
    const first = list.getByRole('img', { name: 'Donation Flow flow 1, from Kindred' })
    await expect(first).toHaveAttribute('src', `${MOBBIN_IMAGES}flow-0.png`)
    await expect
      .poll(() => first.evaluate((img: HTMLImageElement) => img.complete && img.naturalWidth))
      .toBe(1)
    await expect(
      list.getByRole('link', { name: /View on Mobbin: Donation Flow flow 1/ }),
    ).toHaveAttribute('href', 'https://mobbin.com/flows/flow-0')
    await expect(box.getByRole('link', { name: /^Mobbin/ })).toHaveAttribute(
      'href',
      'https://mobbin.com',
    )
    await expect(box.getByText('1 of 3 design searches left for your team.')).toBeVisible()
    expect((await scan(page)).violations).toEqual([])
    await noSideways(page)

    // The last search, then one more: the quota message, and no more search box.
    await input.fill('donation receipt')
    await input.press('Enter')
    const alert = box.getByTestId('inspiration-quota')
    await expect(alert).toBeVisible()
    await expect(alert).toBeFocused() // the form went away: focus moves to the message
    await expect(alert).toContainText('Design quota reached')
    await expect(alert).toContainText('used all 3 of its design searches')
    await expect(box.getByRole('button', { name: 'Search' })).toHaveCount(0)
    // What the last search found stays on screen.
    await expect(
      box.getByRole('list', { name: 'Mobbin flows for “donation receipt”' }),
    ).toBeVisible()
    expect(searched).toEqual(['donation flow', 'donation receipt'])
    expect((await scan(page)).violations).toEqual([])
    await noSideways(page)
  })
}

test('a search that hits the quota shows the message at once', async ({ page }) => {
  await preparePage(page, 'dark')
  await mockTeam(page)
  const quota = { used: 2, limit: 3 }
  await mockInspiration(page, quota)
  await gotoReady(page, '/teams/team-1?tab=ideas', 'dark')
  const box = await section(page)
  quota.used = 3 // a teammate used the last search from Claude Code meanwhile
  await box.getByLabel('What are you designing?').fill('checkout')
  await box.getByRole('button', { name: 'Search' }).click()
  await expect(box.getByTestId('inspiration-quota')).toContainText('Design quota reached')
})

const STATES = [
  {
    name: 'switched off (D-02)',
    state: 'off',
    message:
      'Searching Mobbin from the team page isn’t switched on yet: FaithTech is still confirming with Mobbin that everyone on a team may see its results.',
  },
  {
    name: 'not set up',
    state: 'not_set_up',
    message:
      'Design inspiration isn’t set up for this event yet (PathCreators has no Mobbin account connected). Tell an organiser.',
  },
  {
    name: 'not available now',
    state: 'unavailable',
    message: 'Event closed. The build window has ended, so design inspiration is off.',
  },
] as const

for (const theme of THEMES) {
  for (const s of STATES) {
    test(`${theme} theme: ${s.name} says why, with no search box`, async ({ page }) => {
      await preparePage(page, theme)
      await mockTeam(page)
      await page.route('**/api/inspiration/teams/team-1', (route) =>
        route.fulfill({ json: status({ used: 0, limit: 0 }, s.state, s.message) }),
      )
      await gotoReady(page, '/teams/team-1?tab=ideas', theme)
      const box = await section(page)
      await expect(box.getByText(s.message)).toBeVisible()
      await expect(box.getByLabel('What are you designing?')).toHaveCount(0)
      expect((await scan(page)).violations).toEqual([])
    })
  }

  test(`${theme} theme: a failed search says so and keeps the form`, async ({ page }) => {
    await preparePage(page, theme)
    await mockTeam(page)
    await page.route('**/api/inspiration/teams/team-1', (route) =>
      route.fulfill({ json: status({ used: 0, limit: 5 }) }),
    )
    await page.route('**/api/inspiration/teams/team-1/search', (route) =>
      route.fulfill({
        status: 502,
        json: {
          detail: {
            code: 'upstream_error',
            message:
              'Mobbin didn’t answer properly (HTTP 500). Try again shortly. This search didn’t count against your team’s quota.',
          },
        },
      }),
    )
    await gotoReady(page, '/teams/team-1?tab=ideas', theme)
    const box = await section(page)
    await box.getByLabel('What are you designing?').fill('checkout')
    await box.getByRole('button', { name: 'Search' }).click()
    await expect(box.getByRole('alert')).toContainText('That search didn’t work.')
    await expect(box.getByRole('alert')).toContainText('didn’t count against your team’s quota')
    await expect(box.getByRole('button', { name: 'Search' })).toBeVisible()
    expect((await scan(page)).violations).toEqual([])
  })
}

test('loading and empty results', async ({ page }) => {
  await preparePage(page, 'light')
  await mockTeam(page)
  let release: () => void = () => undefined
  const held = new Promise<void>((resolve) => {
    release = resolve
  })
  await page.route('**/api/inspiration/teams/team-1', (route) =>
    route.fulfill({ json: status({ used: 0, limit: 5 }) }),
  )
  await page.route('**/api/inspiration/teams/team-1/search', async (route) => {
    await held
    await route.fulfill({
      json: { ...results('zzz qq', 'screen', { used: 1, limit: 5 }), results: [] },
    })
  })
  await gotoReady(page, '/teams/team-1?tab=ideas', 'light')
  const box = await section(page)
  await box.getByLabel('What are you designing?').fill('zzz qq')
  await box.getByRole('button', { name: 'Search' }).click()
  await expect(box.getByRole('status').filter({ hasText: 'Searching Mobbin…' })).toBeVisible()
  // Not disabled (that would drop keyboard focus): a second submit is ignored instead.
  await expect(box.getByRole('button', { name: 'Searching…' })).toHaveAttribute(
    'aria-disabled',
    'true',
  )
  expect((await scan(page)).violations).toEqual([])
  release()
  await expect(box.getByText('Nothing matched “zzz qq”')).toBeVisible()
  expect((await scan(page)).violations).toEqual([])
})
