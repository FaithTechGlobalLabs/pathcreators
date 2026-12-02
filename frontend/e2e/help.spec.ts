import { expect, test, type Page } from '@playwright/test'

import { eventManagerSession, gotoReady, preparePage, scan, THEMES } from './fixtures'

/**
 * Help requests (E11.S2, TBX-04, INS-10) with the API answered by the test: axe in both themes
 * at desktop and phone size for the console's help inbox (a request opened to show its team
 * context and doctor report) and the team page's Get help section (form open, a resolved
 * request with the manager's note). The end-to-end demo is backend/tests/db/test_help_requests.py.
 */

const EVENT = '11111111-1111-4111-8111-111111111111'
const REQUEST = '44444444-4444-4444-8444-444444444444'
const ME = eventManagerSession.user.id

const item = {
  id: REQUEST,
  status: 'in_progress',
  source: 'creator',
  team_id: 'team-1',
  team_name: 'Lamplight',
  raised_by: { user_id: 'u-daniel', display_name: 'Daniel Saad' },
  message: "Claude Code says it can't reach the gateway.",
  created_at: '2030-03-10T18:05:00Z',
  updated_at: '2030-03-10T18:07:00Z',
  assigned_at: '2030-03-10T18:07:00Z',
  resolved_at: null,
  handled_by: { user_id: ME, display_name: 'Sam Event' },
  note: 'Looking at the gateway now.',
  doctor: { overall: 'fail', failed: 1, warnings: 1, creator_version: '1.2.3' },
  redactions: 1,
}

const second = {
  ...item,
  id: '55555555-5555-4555-8555-555555555555',
  status: 'open',
  source: 'web',
  team_id: 'team-2',
  team_name: 'Beacon',
  raised_by: { user_id: 'u-lina', display_name: 'Lina Haddad' },
  message: null,
  handled_by: null,
  assigned_at: null,
  note: null,
  doctor: null,
  redactions: 0,
}

const detail = {
  ...item,
  team_context: {
    team: { status: 'approved', members: 3, builders: 2 },
    event: { status: 'open' },
    environment: { state: 'failed', last_error: 'The database server refused the connection.' },
    repository: { stage: 'ready', full_name: 'faithtech/lamplight', last_error: null },
    app: { deployed: true, url: 'https://lamplight.apps.pathcreators.test' },
  },
  doctor_report: {
    creator_version: '1.2.3',
    overall: 'fail',
    checks: [
      { id: 'signin', title: 'Sign-in', status: 'ok', message: 'Signed in as Daniel Saad.' },
      {
        id: 'gateway',
        title: 'AI gateway',
        status: 'fail',
        message: "The AI gateway didn't answer.",
        fix: 'Check your internet connection, then run creator doctor again.',
      },
      {
        id: 'quota',
        title: 'Team AI quota',
        status: 'warn',
        message: 'Your team has used 85% of its AI quota.',
        fix: 'Ask an organiser whether your team can get more.',
      },
    ],
  },
}

async function mockConsole(page: Page) {
  await page.route('**/api/events', (route) =>
    route.fulfill({
      json: [
        {
          id: EVENT,
          name: 'Build Night Beirut',
          status: 'open',
          timezone: 'Asia/Beirut',
          starts_at: '2030-03-10T16:00:00Z',
          ends_at: '2030-03-10T22:00:00Z',
        },
      ],
    }),
  )
  await page.route(`**/api/intake-summary/events/${EVENT}`, (route) =>
    route.fulfill({ status: 404, json: { detail: { code: 'not_found', message: 'none' } } }),
  )
  await page.route(`**/api/team-environments/events/${EVENT}`, (route) =>
    route.fulfill({
      json: {
        event_id: EVENT,
        provisioning_enabled: true,
        environments: [],
        approved_without_environment: [],
      },
    }),
  )
  await page.route(`**/api/help/events/${EVENT}*`, (route) =>
    route.fulfill({
      json: {
        event_id: EVENT,
        counts: { open: 1, in_progress: 1, resolved: 0 },
        requests: [second, item],
        managers: [
          { user_id: ME, display_name: 'Sam Event' },
          { user_id: 'u-ruth', display_name: 'Ruth Manager' },
        ],
      },
    }),
  )
  await page.route(`**/api/help/requests/${REQUEST}`, (route) => route.fulfill({ json: detail }))
}

const participant = {
  ...eventManagerSession,
  user: { ...eventManagerSession.user, display_name: 'Daniel Saad', roles: ['participant'] },
}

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
      display_name: 'Daniel Saad',
      role: 'member',
      is_builder: true,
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

/** Daniel's resolved request from Creator, and a teammate's still open (its words stay theirs). */
const RESOLVED = {
  id: REQUEST,
  status: 'resolved',
  source: 'creator',
  message: "Claude Code says it can't reach the gateway.",
  created_at: '2030-03-10T18:05:00Z',
  updated_at: '2030-03-10T18:20:00Z',
  resolved_at: '2030-03-10T18:20:00Z',
  handled_by: { user_id: 'u-ruth', display_name: 'Ruth Manager' },
  note: 'The gateway was down for 5 minutes. Try again now.',
}
const TEAMMATES = {
  id: 'r-lina',
  status: 'open',
  source: 'web',
  raised_by: { user_id: 'u-lina', display_name: 'Lina Haddad' },
  mine: false,
  message: null,
  created_at: '2030-03-10T18:30:00Z',
  updated_at: '2030-03-10T18:30:00Z',
  resolved_at: null,
  handled_by: null,
  note: null,
}

async function mockTeamPage(page: Page) {
  await page.route('**/api/teams/team-1', (route) => route.fulfill({ json: team }))
  await page.route('**/api/help/teams/team-1/mine', (route) =>
    route.fulfill({
      json: {
        team_id: 'team-1',
        can_ask: true,
        retry_after_seconds: null,
        requests: [{ ...RESOLVED, has_doctor_report: true, redactions: 1 }],
      },
    }),
  )
  await page.route(
    (url) => url.pathname === '/api/help/teams/team-1',
    (route) =>
      route.fulfill({
        json: {
          team_id: 'team-1',
          counts: { open: 1, in_progress: 0, resolved: 1 },
          requests: [
            TEAMMATES,
            {
              ...RESOLVED,
              raised_by: { user_id: ME, display_name: 'Daniel Saad' },
              mine: true,
            },
          ],
        },
      }),
  )
  await page.route('**/api/help/teams/team-1/count', (route) =>
    route.fulfill({ json: { team_id: 'team-1', open: 1, in_progress: 0, unresolved: 1 } }),
  )
}

/** Elements inside `selector` that stick out past the screen's right edge (cut off on phones). */
async function stickingOut(page: Page, selector: string): Promise<string[]> {
  const width = page.viewportSize()?.width ?? 0
  // A drawer sliding in is off to the right until it lands.
  await page.waitForFunction(() =>
    document
      .getAnimations()
      .every((a) => a.playState !== 'running' || a.effect?.getTiming().iterations === Infinity),
  )
  return page.evaluate(
    ({ w, sel }) => {
      // Inside a row meant to scroll sideways (tabs, filters, the console sections, a code line)
      // is reachable, not cut off.
      const scrolls = (el: HTMLElement) =>
        el.closest('[role="tablist"], [role="radiogroup"], pre, nav ul') !== null
      const out: string[] = []
      for (const el of document.querySelectorAll<HTMLElement>(sel)) {
        const box = el.getBoundingClientRect()
        if (box.width > 0 && box.right > w + 1 && !scrolls(el))
          out.push(`${el.tagName} ${el.textContent.slice(0, 40)}`)
      }
      return out
    },
    { w: width, sel: selector },
  )
}

for (const theme of THEMES) {
  test.describe(`help requests, ${theme} theme`, () => {
    test('the console help inbox, with a request opened: no axe violations', async ({ page }) => {
      await preparePage(page, theme)
      await mockConsole(page)
      await gotoReady(page, '/console/help', theme)
      // A queue beside the open request (C-08); on a phone the request opens over the queue.
      const inbox = page.getByRole('list', { name: 'Help requests' })
      await expect(inbox.getByRole('button', { name: /Beacon/ })).toBeVisible()
      await inbox.getByRole('button', { name: /Lamplight/ }).click()
      const lamplight = page
        .getByRole('region', { name: 'Help request from Lamplight' })
        .or(page.getByRole('dialog', { name: 'Lamplight' }))
      await expect(lamplight.getByText('Doctor: 1 failed')).toBeVisible()
      await lamplight
        .getByRole('button', { name: 'Show the team context and doctor report' })
        .click()
      await expect(lamplight.getByRole('list', { name: 'Doctor checks' })).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      )
      expect(overflow).toBeLessThanOrEqual(0)
      // Nothing sticks out of the request or past the screen's edge, filters included (#38).
      const width = page.viewportSize()?.width ?? 0
      const sticking = await page.evaluate((w) => {
        const out: string[] = []
        for (const el of document.querySelectorAll<HTMLElement>(
          '[role="dialog"] *, [role="region"] *, [role="radiogroup"] *, [role="tablist"] *',
        )) {
          const box = el.getBoundingClientRect()
          if (box.width > 0 && box.right > w + 1)
            out.push(`${el.tagName} ${el.textContent.slice(0, 40)}`)
        }
        return out
      }, width)
      expect(sticking).toEqual([])
    })

    test('the team page Help tab and the header drawer: no axe violations', async ({ page }) => {
      await preparePage(page, theme, { session: participant })
      await mockTeamPage(page)
      await gotoReady(page, '/teams/team-1?tab=help', theme)
      const help = page.locator('section', {
        has: page.getByRole('heading', { name: 'Get help', level: 2 }),
      })
      await expect(help.getByText('Ruth Manager marked it as resolved.')).toBeVisible()
      // The team's requests: a teammate's too, by name, without their words.
      await expect(help.getByText(/Lina Haddad asked/)).toBeVisible()
      await expect(help.getByLabel(/What's wrong/)).toBeVisible()
      await expect(
        help
          .getByRole('list', { name: 'What happened to this request' })
          .last()
          .getByRole('listitem'),
      ).toHaveCount(3)
      expect((await scan(page)).violations).toEqual([])

      // The same, one press away from anywhere: the header's Get help drawer.
      await page.getByRole('button', { name: 'Get help 1 open' }).click()
      const drawer = page.getByRole('dialog', { name: 'Get help' })
      await expect(drawer.getByText('Ruth Manager marked it as resolved.')).toBeVisible()
      // The guide's how-to on asking for help, one link away.
      await expect(drawer.getByRole('link', { name: 'Read the guide' })).toHaveAttribute(
        'href',
        '/guide/how-to/team-member/ask-for-help.html',
      )
      expect((await scan(page)).violations).toEqual([])
      // Nothing in the drawer is cut off on the right (a phone at 390px).
      expect(await stickingOut(page, '[role="dialog"] *')).toEqual([])
    })

    test('help fits a 320px and a 390px phone: inbox, request, Help tab and drawer', async ({
      page,
    }, info) => {
      test.skip(info.project.name !== 'phone', 'phone sizes only')
      await preparePage(page, theme, { session: participant })
      await mockTeamPage(page)
      for (const width of [320, 390]) {
        await page.setViewportSize({ width, height: 800 })
        await gotoReady(page, '/teams/team-1?tab=help', theme)
        const help = page.locator('section', {
          has: page.getByRole('heading', { name: 'Get help', level: 2 }),
        })
        await expect(help.getByText('Ruth Manager marked it as resolved.')).toBeVisible()
        expect(await stickingOut(page, 'main *'), `Help tab at ${String(width)}px`).toEqual([])
        await page.getByRole('button', { name: 'Get help 1 open' }).click()
        const drawer = page.getByRole('dialog', { name: 'Get help' })
        await expect(drawer.getByText('Ruth Manager marked it as resolved.')).toBeVisible()
        expect(
          await stickingOut(page, '[role="dialog"] *'),
          `drawer at ${String(width)}px`,
        ).toEqual([])
        await page.keyboard.press('Escape')
      }
      await page.unrouteAll({ behavior: 'ignoreErrors' })
      await preparePage(page, theme)
      await mockConsole(page)
      for (const width of [320, 390]) {
        await page.setViewportSize({ width, height: 800 })
        await gotoReady(page, '/console/help', theme)
        const inbox = page.getByRole('list', { name: 'Help requests' })
        expect(await stickingOut(page, 'body *'), `inbox at ${String(width)}px`).toEqual([])
        await inbox.getByRole('button', { name: /Lamplight/ }).click()
        const request = page.getByRole('dialog', { name: 'Lamplight' })
        // Closed, the long "Show the team context and doctor report" button wraps (it pushed
        // the whole request past the right edge at 390px).
        await expect(request.getByText('Doctor: 1 failed')).toBeVisible()
        expect(
          await stickingOut(page, '[role="dialog"] *'),
          `request at ${String(width)}px`,
        ).toEqual([])
        await request
          .getByRole('button', { name: 'Show the team context and doctor report' })
          .click()
        await expect(request.getByRole('list', { name: 'Doctor checks' })).toBeVisible()
        expect(
          await stickingOut(page, '[role="dialog"] *'),
          `request details at ${String(width)}px`,
        ).toEqual([])
        await page.keyboard.press('Escape')
      }
    })
  })
}
