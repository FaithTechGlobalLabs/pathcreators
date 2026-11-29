import { expect, test, type Page } from '@playwright/test'

import { eventManagerSession, gotoReady, preparePage, scan, THEMES } from './fixtures'

/**
 * Intake screens (E05.S1) with the API answered by the test: every wizard step and the team
 * page's intake section, axe in both themes at desktop and phone size. The live demo against a
 * running stack is intake-demo.spec.ts.
 */

const ME = eventManagerSession.user.id

const leaderSession = {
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
    member(ME, 'Lina Haddad', { role: 'leader', is_builder: true }),
    member('u-2', 'Maya Cohen'),
    member('u-3', 'Daniel Saad', { is_builder: true }),
  ],
  my_user_id: ME,
  my_role: 'leader',
  permissions: { manage: true, edit_own_flag: true, leave: false, changes_open: true },
  created_at: '2030-01-01T10:00:00Z',
  withdrawn_at: null,
}

const chromebook = {
  id: 'chromebook',
  label: 'Chromebook',
  hint: null,
  family: 'chromeos',
  support: 'unsupported',
  message:
    'Creator doesn’t run on Chromebooks. You can pair with a teammate, ask your event manager about a loan laptop, or join as a participant instead.',
}

const devices = {
  options: [
    {
      id: 'macos-13-plus',
      label: 'Mac with macOS 13 (Ventura) or newer',
      hint: 'To check: open the Apple menu, then About This Mac.',
      family: 'macos',
      support: 'supported',
      message: null,
    },
    {
      id: 'windows-10-11',
      label: 'Windows 10 or 11 laptop',
      hint: 'To check: open Start, then Settings, System and About.',
      family: 'windows',
      support: 'supported',
      message: null,
    },
    chromebook,
  ],
}

const answers = {
  skill_level: 'some_experience',
  roles: ['design', 'back_end'],
  device: chromebook,
  needs: 'Step-free access, please',
  updated_at: '2030-01-05T10:00:00Z',
}

const myIntake = {
  team_id: 'team-1',
  team_name: 'Lamplight',
  event_name: event.name,
  event_starts_at: event.starts_at,
  event_timezone: event.timezone,
  is_builder: true,
  is_leader: true,
  editable: true,
  status: 'complete',
  missing: [],
  answers,
}

const project = {
  team_id: 'team-1',
  summary: 'A prayer-request app for our church’s youth group.',
  updated_at: '2030-01-05T10:00:00Z',
  can_edit: true,
}

const intakes = {
  team_id: 'team-1',
  viewer: 'leader',
  members: [
    {
      ...member(ME, 'Lina Haddad', { role: 'leader', is_builder: true }),
      status: 'complete',
      missing: [],
      answers,
    },
    {
      ...member('u-2', 'Maya Cohen'),
      status: 'in_progress',
      missing: ['roles'],
      answers: { ...answers, roles: [], device: null, needs: null },
    },
    {
      ...member('u-3', 'Daniel Saad', { is_builder: true }),
      status: 'not_started',
      missing: ['skill_level', 'roles', 'device_os'],
      answers: { skill_level: null, roles: [], device: null, needs: null, updated_at: null },
    },
  ],
  counts: { complete: 1, in_progress: 1, not_started: 1, device_flags: 1 },
}

async function mockIntake(page: Page) {
  await page.route('**/api/teams/team-1', (route) => route.fulfill({ json: team }))
  await page.route('**/api/teams/team-1/invites', (route) =>
    route.fulfill({ json: { invites: [], join_link: null } }),
  )
  await page.route('**/api/intake/devices', (route) => route.fulfill({ json: devices }))
  await page.route('**/api/intake/teams/team-1/me', (route) => route.fulfill({ json: myIntake }))
  await page.route('**/api/intake/teams/team-1/project', (route) =>
    route.fulfill({ json: project }),
  )
  await page.route('**/api/intake/teams/team-1/members', (route) =>
    route.fulfill({ json: intakes }),
  )
}

const STEPS = [
  ['skill', 'Your experience'],
  ['roles', 'What you’d like to do'],
  ['device', 'Your laptop'],
  ['needs', 'Anything we should know'],
  ['project', 'Your team’s project'],
  ['review', 'Check your answers'],
] as const

for (const theme of THEMES) {
  test.describe(`intake screens, ${theme} theme`, () => {
    for (const [step, title] of STEPS) {
      test(`wizard step "${step}": no axe violations`, async ({ page }) => {
        await preparePage(page, theme, { session: leaderSession })
        await mockIntake(page)
        await gotoReady(page, `/teams/team-1/intake?step=${step}`, theme)
        await expect(page.getByRole('heading', { name: title, level: 2 })).toBeVisible()
        if (step === 'device') {
          await expect(page.getByTestId('device-flag')).toContainText(
            'Creator won’t run on this device.',
          )
        }
        expect((await scan(page)).violations).toEqual([])
        // Nothing scrolls sideways on a phone.
        const overflow = await page.evaluate(
          () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
        )
        expect(overflow).toBeLessThanOrEqual(0)
      })
    }

    test('team page intake section, opened: no axe violations', async ({ page }) => {
      await preparePage(page, theme, { session: leaderSession })
      await mockIntake(page)
      await gotoReady(page, '/teams/team-1', theme)
      const status = page.getByRole('list', { name: 'Intake status' })
      await expect(status.getByRole('listitem')).toHaveCount(3)
      await expect(page.getByText(project.summary)).toBeVisible()
      await status.getByText('Lina Haddad').click()
      await expect(status.getByText('Step-free access, please')).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
    })
  })
}

test('the wizard works with the keyboard alone', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'keyboard test on desktop only')
  await preparePage(page, 'light', { session: leaderSession })
  await mockIntake(page)
  let saved: unknown = null
  await page.route('**/api/intake/teams/team-1/me', async (route) => {
    if (route.request().method() === 'PATCH') {
      saved = route.request().postDataJSON()
      await route.fulfill({
        json: { ...myIntake, answers: { ...answers, skill_level: 'experienced' } },
      })
    } else {
      await route.fulfill({ json: myIntake })
    }
  })
  await gotoReady(page, '/teams/team-1/intake?step=skill', 'light')
  const chosen = page.getByRole('radio', { name: /I’ve built a little/ })
  await expect(chosen).toBeChecked()
  await chosen.focus()
  await page.keyboard.press('ArrowDown')
  await expect(page.getByRole('radio', { name: /I build apps or websites often/ })).toBeChecked()
  await page.getByRole('button', { name: 'Save and continue' }).focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'What you’d like to do' })).toBeFocused()
  expect(saved).toEqual({ skill_level: 'experienced' })
})
