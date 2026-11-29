import { expect, test, type Page } from '@playwright/test'

import {
  eventManagerSession,
  gotoReady,
  preparePage,
  scan,
  signedOutSession,
  THEMES,
} from './fixtures'

/**
 * Team screens (E04.S3.T4) with the API answered by the test: axe in both themes at desktop and
 * phone size for your teams, the leader's team page and the join page (signed out and in).
 * The live demo against a running stack is teams-demo.spec.ts.
 */

const ME = eventManagerSession.user.id

const participant = {
  ...eventManagerSession,
  user: { ...eventManagerSession.user, display_name: 'Lina Haddad', roles: ['participant'] },
}

const event = {
  id: 'ev-1',
  name: 'Build Night Beirut',
  timezone: 'Asia/Beirut',
  starts_at: '2030-03-10T16:00:00Z',
  ends_at: '2030-03-10T22:00:00Z',
  max_team_size: 6,
}

const member = (user_id: string, display_name: string, extra: object = {}) => ({
  user_id,
  display_name,
  role: 'member',
  is_builder: false,
  joined_at: '2030-01-02T10:00:00Z',
  ...extra,
})

const team = {
  id: 'team-1',
  name: 'Lamplight',
  status: 'pending',
  event,
  leader_user_id: ME,
  members: [
    member(ME, 'Lina Haddad', { role: 'leader' }),
    member('u-2', 'Maya Cohen'),
    member('u-3', 'Daniel Saad', { is_builder: true }),
  ],
  my_user_id: ME,
  my_role: 'leader',
  permissions: { manage: true, edit_own_flag: true, leave: false, changes_open: true },
  created_at: '2030-01-01T10:00:00Z',
  withdrawn_at: null,
}

const invites = {
  invites: [
    {
      id: 'inv-1',
      email: 'grace@example.org',
      created_at: '2030-01-03T10:00:00Z',
      expires_at: '2030-01-10T10:00:00Z',
    },
  ],
  join_link: {
    id: 'link-1',
    created_at: '2030-01-03T10:00:00Z',
    expires_at: '2030-01-10T10:00:00Z',
    expired: false,
  },
}

const preview = {
  kind: 'email',
  team_name: 'Lamplight',
  leader_name: 'Lina Haddad',
  event,
  members: 3,
  full: false,
  sent_to: 'g***@example.org',
}

async function mockTeams(page: Page) {
  await page.route('**/api/teams/mine', (route) =>
    route.fulfill({
      json: [{ id: team.id, name: team.name, status: 'pending', event, my_role: 'leader' }],
    }),
  )
  await page.route('**/api/teams/open-events', (route) =>
    route.fulfill({
      json: [
        { event, max_teams: 10, teams: 3, full: false, my_team_id: team.id },
        {
          event: { ...event, id: 'ev-2', name: 'Build Night Amman' },
          max_teams: 10,
          teams: 4,
          full: false,
          my_team_id: null,
        },
      ],
    }),
  )
  await page.route('**/api/teams/team-1', (route) => route.fulfill({ json: team }))
  await page.route('**/api/teams/team-1/invites', (route) => route.fulfill({ json: invites }))
  await page.route('**/api/teams/invites/preview', (route) => route.fulfill({ json: preview }))
}

for (const theme of THEMES) {
  test.describe(`team screens, ${theme} theme`, () => {
    test('your teams: no axe violations', async ({ page }) => {
      await preparePage(page, theme, { session: participant })
      await mockTeams(page)
      await gotoReady(page, '/teams', theme)
      await expect(page.getByRole('link', { name: 'Lamplight' })).toBeVisible()
      await expect(
        page.getByRole('link', { name: 'Register a team for Build Night Amman' }),
      ).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
    })

    test("the leader's team page: no axe violations", async ({ page }) => {
      await preparePage(page, theme, { session: participant })
      await mockTeams(page)
      await gotoReady(page, '/teams/team-1', theme)
      await expect(page.getByRole('heading', { name: 'Lamplight', level: 1 })).toBeVisible()
      await expect(page.getByRole('list', { name: 'Team members' })).toBeVisible()
      await expect(page.getByText('grace@example.org')).toBeVisible()
      await expect(page.getByText(/We only show it once/)).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
    })

    test('a confirm dialog on the team page: no axe violations', async ({ page }) => {
      await preparePage(page, theme, { session: participant })
      await mockTeams(page)
      await gotoReady(page, '/teams/team-1', theme)
      await page.getByRole('button', { name: 'Remove Maya Cohen' }).click()
      // Scan at rest: the pointer would otherwise sit on the dialog's button, and the shared
      // destructive button's dark-theme hover colour is 4.21:1 (reported to fe-components).
      await page.mouse.move(0, 0)
      // …and once the dialog has finished fading in, so axe sees its final colours.
      await page.waitForFunction(() =>
        document.getAnimations().every((animation) => animation.playState !== 'running'),
      )
      await expect(
        page.getByRole('dialog', { name: 'Remove Maya Cohen from the team?' }),
      ).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
    })

    test('the join page, signed out: no axe violations', async ({ page }) => {
      await preparePage(page, theme, { session: signedOutSession })
      await mockTeams(page)
      await gotoReady(page, '/join#token=tok_ABCDEFGHIJKLMNOPQRSTUVWX', theme)
      await expect(page.getByRole('heading', { name: 'Join Lamplight' })).toBeVisible()
      await expect(page.getByRole('button', { name: 'Sign in to join' })).toBeVisible()
      await expect(page).toHaveURL(/\/join$/)
      expect((await scan(page)).violations).toEqual([])
    })

    test('the join page, signed in: no axe violations', async ({ page }) => {
      await preparePage(page, theme, { session: participant })
      await mockTeams(page)
      await gotoReady(page, '/join#token=tok_ABCDEFGHIJKLMNOPQRSTUVWX', theme)
      await expect(page.getByRole('button', { name: 'Join team' })).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
    })
  })
}

test('signed out, the invite survives sign-in without going into the URL', async ({ page }) => {
  await preparePage(page, 'light', { session: signedOutSession })
  await mockTeams(page)
  await gotoReady(page, '/join#token=tok_ABCDEFGHIJKLMNOPQRSTUVWX', 'light')
  await page.getByRole('button', { name: 'Sign in to join' }).click()
  await expect(page).toHaveURL(/\/sign-in\?next=%2Fjoin$/)
  const stored = await page.evaluate(() =>
    localStorage.getItem('pathcreators-until-sign-out:pending-invite'),
  )
  // Kept with an expiry (at most 24 hours), and cleared on sign-out.
  const kept = JSON.parse(stored ?? '{}') as { token?: string; expiresAt?: number }
  expect(kept.token).toBe('tok_ABCDEFGHIJKLMNOPQRSTUVWX')
  expect(kept.expiresAt).toBeLessThanOrEqual(Date.now() + 24 * 60 * 60 * 1000)
})

test('the "Your teams" link shows once you are signed in', async ({ page }, testInfo) => {
  await preparePage(page, 'dark', { session: participant })
  await mockTeams(page)
  await gotoReady(page, '/', 'dark')
  if (testInfo.project.name === 'phone') await page.getByRole('button', { name: 'Menu' }).click()
  await page.getByRole('link', { name: 'Your teams' }).click()
  await expect(page.getByRole('heading', { name: 'Your teams', level: 1 })).toBeVisible()
})
