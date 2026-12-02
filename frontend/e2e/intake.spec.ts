import { expect, test, type Page } from '@playwright/test'

import { eventManagerSession, gotoReady, preparePage, scan, THEMES } from './fixtures'

/**
 * Intake screens (E05.S1, E05.S2's GitHub step) with the API answered by the test: every wizard step and the team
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
    'Creator doesn’t run on Chromebooks. You can pair with a teammate, ask an organiser about a loan laptop, or join as a participant instead.',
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

// A 1x1 picture, so the avatar renders without the network.
const AVATAR =
  'data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAxIDEiPjxyZWN0IHdpZHRoPSIxIiBoZWlnaHQ9IjEiIGZpbGw9IiM1YjZiN2EiLz48L3N2Zz4='

const github = {
  username: 'Lina-Pcdemo-X9',
  user_id: 4242,
  avatar_url: AVATAR,
  verified: true,
  state: 'verified',
  checked_at: '2030-01-05T10:00:00Z',
}

const answers = {
  skill_level: 'some_experience',
  roles: ['design', 'back_end'],
  device: chromebook,
  github,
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
  attention: [],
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
  needs_visible: true,
  team_open: true,
  members: [
    {
      ...member(ME, 'Lina Haddad', { role: 'leader', is_builder: true }),
      status: 'complete',
      missing: [],
      attention: [],
      answers,
    },
    {
      ...member('u-2', 'Maya Cohen'),
      status: 'in_progress',
      missing: ['roles'],
      attention: [],
      answers: { ...answers, roles: [], device: null, needs: null },
    },
    {
      ...member('u-3', 'Daniel Saad', { is_builder: true }),
      status: 'not_started',
      missing: ['skill_level', 'roles', 'device_os', 'github_username'],
      attention: [],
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
  ['about', 'About you'],
  ['device', 'Your laptop'],
  ['github', 'Your GitHub username'],
  ['needs', 'Your team’s project'],
  ['review', 'Check your answers'],
  ['done', 'You’re all set'],
] as const

for (const theme of THEMES) {
  test.describe(`intake screens, ${theme} theme`, () => {
    for (const [step, title] of STEPS) {
      test(`wizard step "${step}": no axe violations`, async ({ page }) => {
        await preparePage(page, theme, { session: leaderSession })
        await mockIntake(page)
        await gotoReady(page, `/teams/team-1/intake?step=${step}`, theme)
        await expect(page.getByRole('heading', { name: title, level: 2 })).toBeVisible()
        if (step === 'github') {
          await expect(page.getByText('GitHub found Lina-Pcdemo-X9.')).toBeVisible()
        }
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

    test('GitHub step, username not found and GitHub busy: no axe violations', async ({ page }) => {
      await preparePage(page, theme, { session: leaderSession })
      await mockIntake(page)
      const empty = { ...myIntake, answers: { ...answers, github: null } }
      let busy = false
      await page.route('**/api/intake/teams/team-1/me', async (route) => {
        if (route.request().method() !== 'PATCH') return route.fulfill({ json: empty })
        if (!busy) {
          return route.fulfill({
            status: 422,
            json: {
              detail: {
                code: 'github_username_not_found',
                message:
                  'That GitHub username doesn’t exist. Check the spelling. You can find yours at github.com/settings/profile.',
                field: 'github_username',
              },
            },
          })
        }
        return route.fulfill({
          json: {
            ...myIntake,
            answers: {
              ...answers,
              github: {
                ...github,
                user_id: null,
                avatar_url: null,
                verified: false,
                state: 'unchecked',
              },
            },
            github_notice: {
              code: 'github_busy',
              message:
                'We saved your username, but GitHub is busy right now, so we couldn’t check it yet. You can carry on. Come back to this step later and check it again.',
            },
          },
        })
      })
      await gotoReady(page, '/teams/team-1/intake?step=github', theme)
      const field = page.getByRole('textbox', { name: /Your GitHub username/ })
      await field.fill('lina-does-not-exist')
      await page.getByRole('button', { name: 'Continue' }).click()
      await expect(page.getByText(/That GitHub username doesn’t exist/)).toBeVisible()
      await expect(field).toHaveAttribute('aria-invalid', 'true')
      expect((await scan(page)).violations).toEqual([])

      busy = true
      await field.fill('Lina-Pcdemo-X9')
      await page.getByRole('button', { name: 'Continue' }).click()
      await expect(page.getByText('We couldn’t check your username with GitHub yet.')).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
    })

    test('team page intake section, opened: no axe violations', async ({ page }) => {
      await preparePage(page, theme, { session: leaderSession })
      await mockIntake(page)
      // The intake lives in the Team tab. Everyone's status is a column of the "Your team"
      // members table (a table on desktop, cards on phones; audit E-12), with each member's
      // answers in a side sheet from their row's menu.
      await gotoReady(page, '/teams/team-1?tab=team', theme)
      await expect(page.getByText(project.summary)).toBeVisible()
      const members = page.getByRole('region', { name: 'Your team', exact: true })
      await expect(members.getByText('1 of 3 intakes done · 1 laptop needs a plan')).toBeVisible()
      const rows = members.getByRole('row').or(members.getByRole('listitem'))
      for (const [name, status] of [
        ['Lina Haddad', 'Done'],
        ['Maya Cohen', 'Started'],
        ['Daniel Saad', 'Not started'],
      ] as const) {
        await expect(rows.filter({ hasText: name })).toContainText(status)
      }
      await members.getByRole('button', { name: 'Actions for Lina Haddad' }).click()
      await page.getByRole('menuitem', { name: 'See intake answers' }).click()
      const answersSheet = page.getByRole('dialog', { name: 'Lina Haddad' })
      await expect(answersSheet.getByText('Step-free access, please')).toBeVisible()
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
  await gotoReady(page, '/teams/team-1/intake?step=about', 'light')
  const chosen = page.getByRole('radio', { name: /I’ve built a little/ })
  await expect(chosen).toBeChecked()
  await chosen.focus()
  await page.keyboard.press('ArrowDown')
  await expect(page.getByRole('radio', { name: /I build apps or websites often/ })).toBeChecked()
  await page.getByRole('button', { name: 'Continue' }).focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'Your laptop' })).toBeFocused()
  expect(saved).toEqual({ skill_level: 'experienced' })
})

test('phone: Back and Continue stay in reach at the bottom of the screen', async ({
  page,
}, testInfo) => {
  test.skip(testInfo.project.name !== 'phone', 'the sticky bar matters on phones')
  await preparePage(page, 'dark', { session: leaderSession })
  await mockIntake(page)
  await gotoReady(page, '/teams/team-1/intake?step=device', 'dark')
  await expect(page.getByRole('heading', { name: 'Your laptop', level: 2 })).toBeVisible()
  const back = page.getByRole('button', { name: 'Back' })
  const next = page.getByRole('button', { name: 'Continue' })
  await expect(back).toBeInViewport({ ratio: 1 })
  await expect(next).toBeInViewport({ ratio: 1 })
  // Back then Continue, left to right, as Tab takes them.
  const [b, n] = [await back.boundingBox(), await next.boundingBox()]
  expect((b?.x ?? 0) < (n?.x ?? 0)).toBe(true)
  expect(n?.height).toBeGreaterThanOrEqual(44)
  // Still there after scrolling to the end of the list.
  await page.mouse.wheel(0, 2000)
  await expect(next).toBeInViewport({ ratio: 1 })
})

test('a participant’s stepper shows no step done before they reach it (#13)', async ({ page }) => {
  await preparePage(page, 'dark', { session: leaderSession })
  await mockIntake(page)
  await page.route('**/api/intake/teams/team-1/me', (route) =>
    route.fulfill({
      json: {
        ...myIntake,
        is_builder: false,
        is_leader: false,
        status: 'not_started',
        missing: ['skill_level', 'roles'],
        answers: { skill_level: null, roles: [], device: null, github: null, needs: null },
      },
    }),
  )
  await gotoReady(page, '/teams/team-1/intake?step=about', 'dark')
  await expect(page.getByRole('heading', { name: 'About you', level: 2 })).toBeVisible()
  const states = await page
    .locator('ol li[data-state]')
    .evaluateAll((lis) => lis.map((li) => li.getAttribute('data-state')))
  expect(states).toEqual(['current', 'upcoming', 'upcoming', 'upcoming', 'upcoming'])
})
