import { expect, test, type Page } from '@playwright/test'

import { gotoReady, preparePage, scan, THEMES } from './fixtures'

/**
 * The console's per-team actions and audit log viewer (E12.S2, OPS-02, OPS-03) with the API
 * answered by the test: axe in both themes at desktop and phone size, with the team's Manage
 * view, a confirmation and the audit log open. The live demo is console-actions-demo.spec.ts.
 */

const EVENT = '11111111-1111-4111-8111-111111111111'
const TEAM = '00000000-0000-4000-8000-000000000002'
const PENDING = '00000000-0000-4000-8000-000000000001'
const MAYA = '22222222-2222-4222-8222-222222222222'
const LINA = '33333333-3333-4333-8333-333333333333'

function team(id: string, name: string, extra: object = {}) {
  return {
    team_id: id,
    team_name: name,
    team_status: 'approved',
    stage: 'active',
    needs_attention: false,
    attention: [],
    members: { total: 2, builders: 2, participants: 0 },
    intake: { complete: 2, total: 2 },
    usernames: { verified: 2, unverified: 0, missing: 0 },
    provisioning: { state: 'active', parts: [], last_error: null },
    repo: { created: true, requested: true, url: 'https://github.com/x/y', problem: false },
    invites: { invited: 2, accepted: 2, pending: 0, pending_over_24h: 0, failed: 0 },
    onboarding: { onboarded: 2, builders: 2 },
    ai: {
      status: 'ok',
      percent_used: 40,
      limiting: 'budget',
      used_usd: 12,
      budget_usd: 30,
      spend_cap_usd: 50,
    },
    design: null,
    last_deploy: null,
    deployed_ok: false,
    help: { open: 0, in_progress: 0, oldest_at: null },
    database: null,
    ...extra,
  }
}

const teams = [
  team(PENDING, 'Compass', {
    team_status: 'pending',
    stage: 'awaiting_approval',
    needs_attention: true,
    attention: ['awaiting_approval'],
  }),
  team(TEAM, 'Lamplight'),
]

const overview = {
  event_id: EVENT,
  event_name: 'Build Night Beirut',
  event_timezone: 'Asia/Beirut',
  window_opens_at: '2030-03-10T16:00:00Z',
  window_closes_at: '2030-03-10T22:00:00Z',
  window_open: true,
  generated_at: '2030-03-10T17:00:00Z',
  counts: { teams: 2, needs_attention: 1, by_stage: { awaiting_approval: 1, active: 1 } },
  teams,
}

const sam = { key: 'user:sam', type: 'user', user_id: 'sam', name: 'Sam Organiser', deleted: false }
const auditPage = {
  next_before: null,
  entries: [
    {
      seq: 3,
      at: '2030-03-10T16:31:00Z',
      actor: sam,
      action: 'builder.ai_suspended',
      target_type: 'user',
      target_id: MAYA,
      target_name: 'Maya',
      event_id: EVENT,
      event_name: 'Build Night Beirut',
      team_id: TEAM,
      team_name: 'Lamplight',
      details: { reason_given: true },
      people: {},
      target_deleted: false,
    },
    {
      seq: 2,
      at: '2030-03-10T16:30:00Z',
      actor: sam,
      action: 'quota.changed',
      target_type: 'team_quota',
      target_id: 'q',
      target_name: null,
      event_id: EVENT,
      event_name: 'Build Night Beirut',
      team_id: TEAM,
      team_name: 'Lamplight',
      details: { before: { budget_usd: 30 }, after: { budget_usd: 45 }, reason: 'Demo' },
      people: {},
      target_deleted: false,
    },
    {
      seq: 1,
      at: '2030-03-10T16:00:00Z',
      actor: { key: 'user:x', type: 'user', user_id: 'x', name: 'Deleted account', deleted: true },
      action: 'team.member_left',
      target_type: 'team',
      target_id: TEAM,
      target_name: 'Lamplight',
      event_id: EVENT,
      event_name: 'Build Night Beirut',
      team_id: TEAM,
      team_name: 'Lamplight',
      details: {},
      people: {},
      target_deleted: false,
    },
  ],
}

async function mockConsole(page: Page) {
  const json = (body: unknown) => ({ json: body })
  await page.route('**/api/events', (route) =>
    route.fulfill(
      json([
        {
          id: EVENT,
          name: 'Build Night Beirut',
          status: 'open',
          timezone: 'Asia/Beirut',
          starts_at: '2030-03-10T16:00:00Z',
          ends_at: '2030-03-10T23:00:00Z',
          window_opens_at: '2030-03-10T16:00:00Z',
          window_closes_at: '2030-03-10T22:00:00Z',
          window_closed_early_at: null,
          window_latest_close: '2030-03-11T23:00:00Z',
        },
      ]),
    ),
  )
  await page.route(`**/api/console-overview/events/${EVENT}`, (r) => r.fulfill(json(overview)))
  await page.route(`**/api/events/${EVENT}/access`, (r) =>
    r.fulfill(
      json({
        event_id: EVENT,
        off_team: [],
        teams: [
          {
            team_id: TEAM,
            name: 'Lamplight',
            status: 'approved',
            suspension: null,
            members: [
              {
                user_id: LINA,
                display_name: 'Lina',
                role: 'leader',
                is_builder: true,
                suspension: null,
              },
              {
                user_id: MAYA,
                display_name: 'Maya',
                role: 'member',
                is_builder: true,
                suspension: null,
              },
            ],
          },
        ],
      }),
    ),
  )
  await page.route(`**/api/team-environments/events/${EVENT}`, (r) =>
    r.fulfill(
      json({
        event_id: EVENT,
        provisioning_enabled: true,
        approved_without_environment: [],
        environments: [],
      }),
    ),
  )
  await page.route(`**/api/team-repository/teams/${TEAM}`, (r) =>
    r.fulfill(
      json({
        team_id: TEAM,
        stage: 'ready',
        environment_state: 'active',
        can_create: false,
        suggested_name: 'bnb-lamplight',
        repository: null,
        error: null,
        missing_usernames: [],
        resends_per_day: 3,
        members: [],
      }),
    ),
  )
  await page.route(`**/api/console-actions/teams/${TEAM}/quota`, (r) =>
    r.fulfill(
      json({
        team_id: TEAM,
        team_name: 'Lamplight',
        event_id: EVENT,
        set_up: true,
        source: 'event_defaults',
        budget_usd: 30,
        spend_cap_usd: 50,
        max_budget_usd: 41.03,
        token_limit: 1000,
        request_limit: 100,
        rate_per_minute: 60,
        burst: 10,
        max_concurrent: 4,
        used_usd: 12,
        used_tokens: 400,
        used_requests: 20,
      }),
    ),
  )
  await page.route('**/api/console-actions/audit?**', (r) => r.fulfill(json(auditPage)))
  await page.route('**/api/console-actions/audit/facets**', (r) =>
    r.fulfill(
      json({
        scope: 'some_events',
        actors: [sam],
        actions: ['builder.ai_suspended', 'quota.changed'],
      }),
    ),
  )
}

/** Dialogs fade and zoom in: let that finish so axe measures the real colours. */
async function settled(page: Page) {
  await page.mouse.move(0, 0) // at rest: no hover colours
  // `scan` waits for animations that end (a sheet sliding in); a pulsing status dot never does.
}

function noSideScroll(page: Page) {
  return page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  )
}

for (const theme of THEMES) {
  test.describe(`console actions and audit log, ${theme} theme`, () => {
    test("a team's drawer, a confirmation and the audit log: no axe violations", async ({
      page,
    }, testInfo) => {
      const phone = testInfo.project.name === 'phone'
      await preparePage(page, theme)
      await mockConsole(page)

      // The audit log: a timeline in sentences, filters as menus.
      await gotoReady(page, `/console/audit?event=${EVENT}`, theme)
      const log = page.getByRole('group', { name: 'Audit log entries' })
      await expect(log.locator('ol > li')).toHaveCount(3)
      await expect(log.getByText('Deleted account').first()).toBeVisible()
      await expect(log).not.toContainText('quota.changed')
      expect((await scan(page)).violations).toEqual([])
      expect(await noSideScroll(page)).toBeLessThanOrEqual(0)

      // The team drawer: every action for the team, its members and its recent activity.
      await gotoReady(page, `/console/teams?event=${EVENT}`, theme)
      await page.getByRole('button', { name: 'Lamplight', exact: true }).click()
      const drawer = page.getByRole('dialog', { name: 'Lamplight' })
      await expect(drawer).toBeVisible()
      await settled(page)
      expect((await scan(page)).violations).toEqual([])
      await drawer.getByRole('tab', { name: 'Members' }).click()
      await expect(drawer.getByRole('list', { name: 'Members of Lamplight' })).toBeVisible()
      await drawer.getByRole('tab', { name: 'Activity' }).click()
      await expect(
        drawer.getByRole('list', { name: 'Recent activity for Lamplight' }),
      ).toBeVisible()
      await settled(page)
      expect((await scan(page)).violations).toEqual([])

      // A confirmation with a form: the AI quota.
      await drawer.getByRole('button', { name: 'Change AI quota for Lamplight' }).click()
      const quota = page.getByRole('dialog', { name: "Change Lamplight's AI quota" })
      await expect(quota.getByRole('spinbutton', { name: /AI budget/ })).toHaveValue('30')
      await settled(page)
      expect((await scan(page)).violations).toEqual([])
      await page.keyboard.press('Escape')

      // A destructive one from "⋯": says who loses what, and needs the name typed (C-09).
      await drawer.getByRole('button', { name: 'More' }).click()
      await page.getByRole('menuitem', { name: 'Pause AI…' }).click()
      const pause = page.getByRole('dialog', { name: 'Pause AI access for Lamplight?' })
      await expect(pause.getByText(/lose AI on their next prompt/)).toBeVisible()
      await expect(pause.getByRole('button', { name: 'Pause AI access' })).toBeDisabled()
      await settled(page)
      expect((await scan(page)).violations).toEqual([])
      if (phone) expect(await noSideScroll(page)).toBeLessThanOrEqual(0)
    })
  })
}
