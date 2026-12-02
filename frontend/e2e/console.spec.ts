import { expect, test, type Page } from '@playwright/test'

import { gotoReady, preparePage, scan, THEMES } from './fixtures'

/**
 * The console's first screen, the event intake summary (E05.S3.T3, INT-04), with the API
 * answered by the test: axe in both themes at desktop and phone size, with a team flagged for
 * a missing GitHub username. The live demo is intake-summary-demo.spec.ts.
 */

const EVENT = '11111111-1111-4111-8111-111111111111'

const counts = (pairs: Record<string, number>) =>
  Object.entries(pairs).map(([key, count]) => ({ key, count }))

const mix = (overrides: object = {}) => ({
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
})

const summary = {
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
          display_name: 'Maya Cohen',
          is_builder: false,
          is_leader: false,
          status: 'not_started',
          missing: ['skill_level', 'roles'],
          flags: ['intake_incomplete'],
          device_support: null,
        },
        {
          user_id: 'u-daniel',
          display_name: 'Daniel Saad',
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
}

async function mockConsole(page: Page) {
  await page.route('**/api/events', (route) =>
    route.fulfill({
      json: [
        {
          id: EVENT,
          name: 'Build Night Beirut',
          status: 'upcoming',
          timezone: 'Asia/Beirut',
          starts_at: '2030-03-10T16:00:00Z',
          ends_at: '2030-03-10T22:00:00Z',
        },
      ],
    }),
  )
  await page.route(`**/api/intake-summary/events/${EVENT}`, (route) =>
    route.fulfill({ json: summary }),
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
}

for (const theme of THEMES) {
  test.describe(`console overview, ${theme} theme`, () => {
    test('the intake summary flags a missing GitHub username: no axe violations', async ({
      page,
    }) => {
      await preparePage(page, theme)
      await mockConsole(page)
      await gotoReady(page, '/console/people', theme)
      await expect(page.getByRole('heading', { name: 'Who is coming', level: 1 })).toBeVisible()
      const daniel = page.getByRole('list', { name: 'What Daniel Saad needs' })
      await expect(daniel.getByText('No GitHub username')).toBeVisible()
      await expect(page.getByRole('table', { name: 'Teams' })).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
    })
  })
}
