import { expect, test, type Page } from '@playwright/test'

import { gotoReady, preparePage, scan, THEMES } from './fixtures'

/**
 * The console's teams at a glance (E12.S1, OPS-01) with the API answered by the test: 50 teams,
 * filtered to the ones that need attention, axe in both themes at desktop and phone size. The
 * live demo is console-overview-demo.spec.ts.
 */

const EVENT = '11111111-1111-4111-8111-111111111111'
const NOW = '2030-03-10T17:00:00Z'
const WORDS = ['Lamplight', 'Beacon', 'Harbour', 'Cedar', 'Olive', 'Mustard', 'Ember', 'Compass']

function team(i: number) {
  const problem = i % 5 === 0
  return {
    team_id: `00000000-0000-4000-8000-${String(i).padStart(12, '0')}`,
    team_name: `${WORDS[i % WORDS.length] ?? 'Team'} ${String(i + 1).padStart(2, '0')}`,
    team_status: 'approved',
    stage: i === 0 ? 'failed' : 'active',
    needs_attention: problem,
    attention: i === 0 ? ['provisioning_failed', 'no_deploy'] : problem ? ['help_open'] : [],
    members: { total: 6, builders: 4, participants: 2 },
    intake: { complete: 6, total: 6 },
    usernames: { verified: 4, unverified: 0, missing: 0 },
    provisioning: {
      state: i === 0 ? 'failed' : 'active',
      parts: [
        { part: 'namespace', state: 'succeeded' },
        { part: 'database', state: i === 0 ? 'failed' : 'succeeded' },
      ],
      last_error: null,
    },
    repo: { created: true, requested: true, url: 'https://github.com/faithtech/x', problem: false },
    invites: { invited: 4, accepted: 3, pending: 1, pending_over_24h: 0, failed: 0 },
    onboarding: { onboarded: 4, builders: 4 },
    ai: {
      status: i % 7 === 0 ? 'near_limit' : 'ok',
      percent_used: i % 7 === 0 ? 85 : 30,
      limiting: 'budget',
      used_usd: 15,
      budget_usd: 50,
      spend_cap_usd: 50,
    },
    design: null,
    last_deploy:
      i === 0
        ? null
        : {
            status: 'succeeded',
            started_at: '2030-03-10T16:37:00Z',
            finished_at: '2030-03-10T16:40:00Z',
            log_url: 'https://github.com/faithtech/x/actions/runs/1',
          },
    deployed_ok: i !== 0,
    help: { open: problem && i !== 0 ? 1 : 0, in_progress: 0, oldest_at: null },
    database: { state: 'ok', bytes: 40 * 1024 * 1024, limit_mb: 1024 },
  }
}

const teams = Array.from({ length: 50 }, (_, i) => team(i))
const overview = {
  event_id: EVENT,
  event_name: 'Build Night Beirut',
  event_timezone: 'Asia/Beirut',
  window_opens_at: '2030-03-10T16:00:00Z',
  window_closes_at: '2030-03-10T22:00:00Z',
  window_open: true,
  generated_at: NOW,
  counts: {
    teams: 50,
    needs_attention: teams.filter((t) => t.needs_attention).length,
    by_stage: { failed: 1, active: 49 },
  },
  teams: [...teams].sort((a, b) => Number(b.needs_attention) - Number(a.needs_attention)),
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
          ends_at: '2030-03-10T23:00:00Z',
        },
      ],
    }),
  )
  await page.route(`**/api/console-overview/events/${EVENT}`, (route) =>
    route.fulfill({ json: overview }),
  )
}

for (const theme of THEMES) {
  test.describe(`console teams at a glance, ${theme} theme`, () => {
    test('50 teams, filtered to the ones that need attention: no axe violations', async ({
      page,
    }) => {
      await preparePage(page, theme)
      await mockConsole(page)
      await gotoReady(page, '/console', theme)
      await expect(page.getByRole('heading', { name: 'Teams at a glance', level: 2 })).toBeVisible()
      const table = page.getByRole('table', { name: 'Readiness and usage' })
      await expect(table.getByRole('rowheader')).toHaveCount(50)

      await page.getByRole('checkbox', { name: /Only teams that need attention/ }).click()
      await expect(table.getByRole('rowheader')).toHaveCount(10)
      await expect(page.getByText('Showing 10 of 50 teams.')).toBeVisible()
      await expect(
        table.getByRole('link', { name: /^Setup failed for Lamplight 01/ }),
      ).toBeVisible()
      expect((await scan(page)).violations).toEqual([])

      // The page itself never scrolls sideways; only the table's own box does.
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      )
      expect(overflow).toBeLessThanOrEqual(0)
    })
  })
}
