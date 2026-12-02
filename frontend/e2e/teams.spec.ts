import { expect, test, type Page } from '@playwright/test'

import {
  eventManagerSession,
  gotoReady,
  preparePage,
  scan,
  signedOutSession,
  THEMES,
} from './fixtures'
import { openNav } from './shell-helpers'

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
  team_status: 'pending',
  members: 3,
  member_avatars: [
    { initials: 'LH', is_leader: true },
    { initials: 'MC', is_leader: false },
    { initials: 'DS', is_leader: false },
  ],
  full: false,
  sent_to: 'g***@example.org',
  expires_at: '2030-01-10T10:00:00Z',
}

async function mockTeams(page: Page) {
  await page.route('**/api/teams/mine', (route) =>
    route.fulfill({
      json: [
        {
          id: team.id,
          name: team.name,
          status: 'pending',
          event,
          event_phase: 'upcoming',
          my_role: 'leader',
          is_builder: true,
          my_intake: {
            status: 'not_started',
            step: 1,
            steps: 4,
            next_field: 'skill_level',
            editable: true,
          },
          next_action: {
            kind: 'start_intake',
            label: 'Start your intake',
            href: `/teams/${team.id}/intake`,
          },
        },
      ],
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
  await page.route('**/api/intake/teams/team-1/me', (route) => route.fulfill({ json: intake }))
}

/** Lina's own intake on Lamplight: nothing answered yet. */
const intake = {
  team_id: 'team-1',
  team_name: 'Lamplight',
  event_name: event.name,
  event_starts_at: event.starts_at,
  event_timezone: event.timezone,
  is_builder: true,
  is_leader: true,
  viewer: 'member',
  editable: true,
  closed_because: null,
  status: 'not_started',
  missing: ['skill_level', 'roles', 'device_os', 'github_username'],
  attention: [],
  answers: {
    skill_level: null,
    roles: [],
    device: null,
    github: null,
    needs: null,
    needs_hidden: false,
    updated_at: null,
  },
}

async function noSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  )
  expect(overflow).toBeLessThanOrEqual(0)
}

for (const theme of THEMES) {
  test.describe(`team screens, ${theme} theme`, () => {
    test('your teams: no axe violations', async ({ page }) => {
      await preparePage(page, theme, { session: participant })
      await mockTeams(page)
      await gotoReady(page, '/teams', theme)
      // The next step first: Lina's intake, as the page's one primary button.
      const next = page.getByTestId('next-step')
      await expect(next.getByRole('heading', { name: 'Fill in your intake' })).toBeVisible()
      await expect(next.getByRole('link', { name: /Start your intake/ })).toHaveAttribute(
        'href',
        '/teams/team-1/intake',
      )
      await expect(next.getByRole('img', { name: /3 members/ })).toBeVisible()
      // The avatars overlap only a little, so nobody's initials are hidden (#7).
      const overlaps = await next
        .locator('[data-slot="avatar"]')
        .evaluateAll((els) =>
          els
            .slice(1)
            .map(
              (e, i) =>
                (els[i]?.getBoundingClientRect().right ?? 0) - e.getBoundingClientRect().left,
            ),
        )
      for (const overlap of overlaps) expect(overlap).toBeLessThanOrEqual(4)
      await expect(
        page.getByRole('link', { name: 'Register a team for Build Night Amman' }),
      ).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
      await noSidewaysScroll(page)
    })

    test('your teams, not on a team yet: no axe violations', async ({ page }) => {
      await preparePage(page, theme, { session: participant })
      await mockTeams(page)
      await page.route('**/api/teams/mine', (route) => route.fulfill({ json: [] }))
      await gotoReady(page, '/teams', theme)
      await expect(page.getByRole('heading', { name: "You're not on a team yet" })).toBeVisible()
      await expect(page.getByRole('textbox', { name: 'Invite link' })).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
    })

    test('registering a team: no axe violations', async ({ page }) => {
      await preparePage(page, theme, { session: participant })
      await mockTeams(page)
      await gotoReady(page, '/teams/register/ev-2', theme)
      await expect(page.getByRole('heading', { name: 'Register a team', level: 1 })).toBeVisible()
      await page.getByRole('button', { name: 'Register team' }).click()
      await expect(page.getByText('Add a name for your team, like “Lamplight”.')).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
      await noSidewaysScroll(page)
    })

    test('an invite that no longer works: no axe violations', async ({ page }) => {
      await preparePage(page, theme, { session: participant })
      await mockTeams(page)
      await page.route('**/api/teams/invites/preview', (route) =>
        route.fulfill({
          status: 410,
          json: {
            detail: {
              code: 'invite_invalid',
              message: 'This invite has expired. Ask your team leader for a new one.',
            },
          },
        }),
      )
      await gotoReady(page, '/join#token=tok_ABCDEFGHIJKLMNOPQRSTUVWX', theme)
      await expect(page.getByRole('heading', { name: "This invite doesn't work" })).toBeVisible()
      await expect(page.getByRole('button', { name: 'Forget this invite' })).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
    })

    test("the leader's team page: no axe violations", async ({ page }) => {
      await preparePage(page, theme, { session: participant })
      await mockTeams(page)
      await gotoReady(page, '/teams/team-1?tab=team', theme)
      await expect(page.getByRole('heading', { name: 'Lamplight', level: 1 })).toBeVisible()
      // One members table (cards on a phone), invites as Pending rows.
      await expect(
        page
          .getByRole('table', { name: 'Team members' })
          .or(page.getByRole('list', { name: 'Team members' })),
      ).toBeVisible()
      await expect(page.getByText('grace@example.org')).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
      // Invite teammate: a dialog with the email form and the join link.
      await page.getByRole('button', { name: 'Invite teammate' }).click()
      const dialog = page.getByRole('dialog', { name: 'Invite a teammate' })
      await dialog.getByRole('tab', { name: 'With a link' }).click()
      await expect(dialog.getByText(/We only show it once/)).toBeVisible()
      await page.waitForFunction(() =>
        document.getAnimations().every((animation) => animation.playState !== 'running'),
      )
      expect((await scan(page)).violations).toEqual([])
    })

    test('a confirm dialog on the team page: no axe violations', async ({ page }) => {
      await preparePage(page, theme, { session: participant })
      await mockTeams(page)
      await gotoReady(page, '/teams/team-1?tab=team', theme)
      await page.getByRole('button', { name: 'Actions for Maya Cohen' }).click()
      await page.getByRole('menuitem', { name: 'Remove from team' }).click()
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
      await expect(page.getByText('3 of 6 places taken.')).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
      await noSidewaysScroll(page)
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
  const nav = await openNav(page, testInfo)
  await nav.getByRole('link', { name: 'Your teams' }).click()
  await expect(page.getByRole('heading', { name: 'Your teams', level: 1 })).toBeVisible()
})

test('a member leaves the team: it says so, and goes back to Your teams (#16)', async ({
  page,
}) => {
  await preparePage(page, 'dark', { session: participant })
  await mockTeams(page)
  await page.route('**/api/teams/team-1', (route) =>
    route.fulfill({
      json: {
        ...team,
        leader_user_id: 'u-2',
        members: [
          member('u-2', 'Maya Cohen', { role: 'leader' }),
          member(ME, 'Lina Haddad'),
          member('u-3', 'Daniel Saad', { is_builder: true }),
        ],
        my_role: 'member',
        permissions: { manage: false, edit_own_flag: true, leave: true, changes_open: true },
      },
    }),
  )
  await page.route('**/api/teams/team-1/members/*', (route) =>
    route.fulfill({ json: { team_id: 'team-1', user_id: ME, join_link: null } }),
  )
  await gotoReady(page, '/teams/team-1?tab=team', 'dark')
  await page.getByRole('button', { name: 'Actions for Lina Haddad' }).click()
  await page.getByRole('menuitem', { name: 'Leave team' }).click()
  await page
    .getByRole('dialog', { name: 'Leave this team?' })
    .getByRole('button', { name: 'Leave team' })
    .click()
  await expect(page).toHaveURL(/\/teams$/)
  await expect(page.getByText('You left Lamplight')).toBeVisible()
})
