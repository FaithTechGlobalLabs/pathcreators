import { expect, test, type Page } from '@playwright/test'

import { eventManagerSession, gotoReady, preparePage, scan, THEMES } from './fixtures'

/**
 * The team page (E11.S1, TBX-01, TBX-03, TBX-05; X-10 audit T-01, T-02, T-06), with the API
 * answered by the test: for a leader, a builder and a participant, in both themes, at desktop
 * and phone size. Tabs come in the order the role needs; the Overview's one next step links to
 * the section that does it, in its tab, and keyboard focus lands on that section's heading;
 * the tabs work by keyboard and keep the address; Get help opens a drawer that traps and
 * returns focus; the landmarks and headings read well; no horizontal scrolling on a phone;
 * axe finds nothing on any tab. The end-to-end demo against a real stack is
 * readiness-demo.spec.ts.
 */

const EVENT = '11111111-1111-4111-8111-111111111111'
const ME = eventManagerSession.user.id
// A 1x1 picture, so the avatar renders without the network.
const AVATAR =
  'data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAxIDEiPjxyZWN0IHdpZHRoPSIxIiBoZWlnaHQ9IjEiIGZpbGw9IiM1YjZiN2EiLz48L3N2Zz4='

type Role = 'leader' | 'builder' | 'participant'

function team(role: Role) {
  return {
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
    leader_user_id: role === 'leader' ? ME : 'u-lina',
    members: [
      {
        user_id: role === 'leader' ? ME : 'u-lina',
        display_name: 'Lina Haddad',
        initials: 'LH',
        role: 'leader',
        is_builder: false,
        github_username: null,
        avatar_url: null,
        joined_at: '2030-01-02T10:00:00Z',
      },
      {
        user_id: role === 'leader' ? 'u-daniel' : ME,
        display_name: 'Daniel Saad',
        initials: 'DS',
        role: 'member',
        is_builder: role !== 'participant',
        // A verified GitHub username: the photo, here a 1x1 picture so no network is needed.
        github_username: 'daniel-saad',
        avatar_url: AVATAR,
        joined_at: '2030-01-02T10:00:00Z',
      },
    ],
    my_user_id: ME,
    my_role: role === 'leader' ? 'leader' : 'member',
    decided_at: '2030-01-05T10:00:00Z',
    permissions: {
      manage: role === 'leader',
      edit_own_flag: true,
      leave: role !== 'leader',
      changes_open: true,
    },
    created_at: '2030-01-01T10:00:00Z',
    withdrawn_at: null,
  }
}

type Item = [string, string, string]

function readiness(role: Role, items: Item[]) {
  const list = items.map(([key, status, reason]) => ({ key, status, reason }))
  return {
    team_id: 'team-1',
    role: role === 'builder' ? 'builder' : 'participant',
    is_leader: role === 'leader',
    environment: 'ready',
    items: list,
    next_step: list.find((i) => i.status === 'todo' || i.status === 'problem')?.key ?? null,
    done: list.filter((i) => i.status === 'done').length,
    total: list.length,
  }
}

const CHECKLISTS: Record<Role, Item[]> = {
  leader: [
    ['intake', 'done', 'complete'],
    ['repository', 'todo', 'can_create'],
    ['deploy', 'waiting', 'no_repository'],
  ],
  builder: [
    ['intake', 'todo', 'in_progress'],
    ['github', 'todo', 'missing'],
    ['repository', 'waiting', 'can_create'],
    ['invite', 'waiting', 'no_repository'],
    ['creator', 'todo', 'not_signed_in'],
    ['deploy', 'waiting', 'no_repository'],
  ],
  participant: [
    ['intake', 'todo', 'not_started'],
    ['repository', 'waiting', 'can_create'],
    ['deploy', 'waiting', 'no_repository'],
  ],
}

function intake(role: Role) {
  return {
    team_id: 'team-1',
    team_name: 'Lamplight',
    event_name: 'Build Night Beirut',
    event_starts_at: '2030-03-10T16:00:00Z',
    event_timezone: 'Asia/Beirut',
    is_builder: role === 'builder',
    is_leader: role === 'leader',
    viewer: role === 'leader' ? 'leader' : 'member',
    editable: true,
    closed_because: null,
    status: role === 'leader' ? 'complete' : 'not_started',
    missing: [],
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
}

const notFound = { status: 404, json: { detail: { code: 'not_found', message: 'none' } } }

async function mockTeamPage(page: Page, role: Role, checklist: () => unknown) {
  await page.route('**/api/teams/team-1', (route) => route.fulfill({ json: team(role) }))
  await page.route('**/api/teams/team-1/invites', (route) =>
    route.fulfill({ json: { invites: [], join_link: null } }),
  )
  await page.route('**/api/team-readiness/teams/team-1', (route) =>
    route.fulfill({ json: checklist() }),
  )
  await page.route('**/api/intake/teams/team-1/me', (route) =>
    route.fulfill({ json: intake(role) }),
  )
  await page.route('**/api/intake/teams/team-1/project', (route) =>
    route.fulfill({
      json: { team_id: 'team-1', summary: null, updated_at: null, can_edit: role === 'leader' },
    }),
  )
  await page.route('**/api/intake/teams/team-1/members', (route) => route.fulfill(notFound))
  await page.route('**/api/team-repository/teams/team-1', (route) =>
    route.fulfill({
      json: {
        team_id: 'team-1',
        stage: 'can_create',
        environment_state: 'awaiting_repo',
        can_create: role === 'leader',
        suggested_name: 'build-night-lamplight',
        repository: null,
        error: null,
        missing_usernames: [],
        members: [],
        resends_per_day: 3,
      },
    }),
  )
  await page.route('**/api/deployments/teams/team-1', (route) =>
    route.fulfill({
      json: {
        team_id: 'team-1',
        state: 'never_deployed',
        app_url: 'https://lamplight.apps.pathcreators.test',
        live: null,
        latest: null,
        recent: [],
      },
    }),
  )
  await page.route('**/api/team-context/teams/team-1', (route) =>
    route.fulfill({
      json: {
        team_id: 'team-1',
        app_url: 'https://lamplight.apps.pathcreators.test',
        state: 'never_deployed',
        latest: null,
        live: null,
        recent: [],
        live_sha: null,
        build: null,
        build_pending: false,
        build_error: null,
        app_logs: { collected_at: null, pods: [], logs: [], error: null },
      },
    }),
  )
  await page.route('**/api/ai-usage/teams/team-1', (route) =>
    route.fulfill({
      json: {
        team_id: 'team-1',
        team_name: 'Lamplight',
        event_id: EVENT,
        status: 'ok',
        percent_used: 12,
        limiting: 'budget',
        budget_percent_used: 12,
        used_usd: 4.8,
        budget_usd: 40,
        spend_cap_usd: 50,
        tokens_used: 12345,
        tokens_limit: 2000000,
        requests_used: 12,
        requests_limit: 2000,
        rate_per_minute: 120,
        max_concurrent: 24,
        last_used_at: null,
        message: 'Your team has used 12% of its AI budget.',
      },
    }),
  )
  await page.route('**/api/event-close/teams/team-1/window', (route) =>
    route.fulfill({
      json: {
        team_id: 'team-1',
        event_name: 'Build Night Beirut',
        timezone: 'Asia/Beirut',
        opens_at: '2030-03-14T16:00:00Z',
        closes_at: '2030-03-14T20:00:00Z',
        closed_early: false,
        state: 'open',
      },
    }),
  )
  await page.route('**/api/team-boards/team-1', (route) =>
    route.fulfill({
      json: {
        team_id: 'team-1',
        status: 'preparing',
        mode: 'board_per_team',
        message: 'We’re making your team’s Miro board. This takes a few seconds.',
        view_link: null,
        embed_url: null,
        problem: null,
        can_replace: false,
      },
    }),
  )
  await page.route('**/api/help/teams/team-1/mine', (route) =>
    route.fulfill({
      json: { team_id: 'team-1', can_ask: true, retry_after_seconds: null, requests: [] },
    }),
  )
  await page.route(
    (url) => url.pathname === '/api/help/teams/team-1',
    (route) =>
      route.fulfill({
        json: {
          team_id: 'team-1',
          counts: { open: 0, in_progress: 0, resolved: 0 },
          requests: [],
        },
      }),
  )
  await page.route('**/api/help/teams/team-1/count', (route) =>
    route.fulfill({ json: { team_id: 'team-1', open: 0, in_progress: 0, unresolved: 0 } }),
  )
  await page.route('**/api/creator/release', (route) =>
    route.fulfill({
      json: {
        available: true,
        version: '1.0.0',
        unix_command: 'curl -fsSL https://pathcreators.test/api/creator/install.sh | sh',
        windows_command: 'irm https://pathcreators.test/api/creator/install.ps1 | iex',
      },
    }),
  )
}

const TABS: Record<Role, string[]> = {
  leader: ['Overview', 'Team', 'Build', 'Ideas', 'Help', 'Settings'],
  builder: ['Overview', 'Build', 'Ideas', 'Team', 'Help'],
  participant: ['Overview', 'Ideas', 'Team', 'Build', 'Help'],
}

/** The headings of each tab's sections, in order (main column first, then the side column). */
const BUILD: Record<Role, string[]> = {
  leader: [
    'Your app',
    'App logs and errors',
    'Hosting and after the event',
    'Repository',
    'AI access',
    'AI budget',
  ],
  builder: [
    'Creator on your laptop',
    "Your team's code on your computer",
    'Your app',
    'App logs and errors',
    'Hosting and after the event',
    'Repository',
    'AI access',
    'AI budget',
  ],
  participant: [
    'Your app',
    'App logs and errors',
    'Hosting and after the event',
    'Repository',
    'AI access',
    'AI budget',
  ],
}

/** Where the next step's link goes: a section (its tab opens, focus on its heading) or, for the
 * intake, straight into the intake wizard (#11). */
const NEXT: Record<Role, { link: string; tab?: string; lands?: string; page?: RegExp }> = {
  leader: { link: 'Create your repository', tab: 'Build', lands: 'Repository' },
  builder: { link: 'Finish your intake', page: /\/teams\/team-1\/intake$/ },
  participant: { link: 'Start your intake', page: /\/teams\/team-1\/intake$/ },
}

function tabList(page: Page) {
  return page.getByRole('tablist', { name: 'Team page' })
}

async function noSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  )
  expect(overflow).toBeLessThanOrEqual(0)
}

async function sectionHeadings(page: Page) {
  return page.getByRole('tabpanel').getByRole('heading', { level: 2 }).allTextContents()
}

for (const theme of THEMES) {
  for (const role of ['leader', 'builder', 'participant'] as const) {
    test(`${role}, ${theme} theme: tabs in their order, the next step by keyboard, no axe violations on any tab`, async ({
      page,
    }) => {
      await preparePage(page, theme)
      await mockTeamPage(page, role, () => readiness(role, CHECKLISTS[role]))
      await gotoReady(page, '/teams/team-1', theme)
      await expect(page.getByRole('heading', { name: 'Lamplight', level: 1 })).toBeVisible()
      await expect(tabList(page).getByRole('tab')).toHaveText(TABS[role])

      // The Overview: the one next step, then the checklist.
      const next = page.getByTestId('next-step')
      await expect(next).toBeVisible()
      const checklist = page.getByTestId('readiness')
      const items = checklist.getByRole('list', { name: 'Your checklist' }).getByRole('listitem')
      await expect(items).toHaveCount(CHECKLISTS[role].length)
      if (role === 'participant') {
        await expect(checklist.getByText('Creator on your laptop')).toHaveCount(0)
      }
      expect((await scan(page)).violations).toEqual([])
      await noSidewaysScroll(page)

      // Every other tab: its sections, no axe violations, nothing wider than the screen.
      for (const name of TABS[role].slice(1)) {
        await tabList(page).getByRole('tab', { name }).click()
        await expect(tabList(page).getByRole('tab', { name })).toHaveAttribute(
          'aria-selected',
          'true',
        )
        await expect(page).toHaveURL(new RegExp(`\\?tab=${name.toLowerCase()}`))
        if (name === 'Build') expect(await sectionHeadings(page)).toEqual(BUILD[role])
        expect((await scan(page)).violations, `${name} tab`).toEqual([])
        await noSidewaysScroll(page)
      }

      // Back to the Overview; the next step's link, by keyboard: its tab opens and focus
      // lands on the section that does it (or the intake opens).
      await tabList(page).getByRole('tab', { name: 'Overview' }).click()
      const link = page.getByTestId('next-step').getByRole('link', { name: NEXT[role].link })
      await link.focus()
      await page.keyboard.press('Enter')
      const goes = NEXT[role]
      if (goes.page) {
        await expect(page).toHaveURL(goes.page)
        return
      }
      await expect(tabList(page).getByRole('tab', { name: goes.tab })).toHaveAttribute(
        'aria-selected',
        'true',
      )
      await expect(page.getByRole('heading', { name: goes.lands, level: 2 })).toBeFocused()
    })
  }
}

test('keyboard: arrows move through the tabs and the address follows; Tab goes into the panel', async ({
  page,
}) => {
  await preparePage(page, 'dark')
  await mockTeamPage(page, 'builder', () => readiness('builder', CHECKLISTS.builder))
  await gotoReady(page, '/teams/team-1', 'dark')
  const overview = tabList(page).getByRole('tab', { name: 'Overview' })
  await overview.focus()
  await page.keyboard.press('ArrowRight')
  const build = tabList(page).getByRole('tab', { name: 'Build' })
  await expect(build).toBeFocused()
  await expect(build).toHaveAttribute('aria-selected', 'true')
  await expect(page).toHaveURL(/\?tab=build$/)
  await page.keyboard.press('End')
  await expect(tabList(page).getByRole('tab', { name: 'Help' })).toBeFocused()
  await page.keyboard.press('Home')
  await expect(overview).toBeFocused()
  await expect(page).toHaveURL(/\/teams\/team-1$/)
  // Tab leaves the tab list for the open panel's content.
  await page.keyboard.press('ArrowRight')
  const panel = page.getByRole('tabpanel', { name: 'Build' })
  await expect(panel.getByRole('heading', { level: 2 }).first()).toBeVisible()
  await page.keyboard.press('Tab')
  expect(
    await panel.evaluate((p) => p.contains(document.activeElement) || p === document.activeElement),
  ).toBe(true)
  // A reload lands on the same tab.
  await page.reload()
  await expect(tabList(page).getByRole('tab', { name: 'Build' })).toHaveAttribute(
    'aria-selected',
    'true',
  )
})

for (const theme of THEMES) {
  test(`the Get help drawer, ${theme} theme: opens by keyboard, keeps focus, gives it back`, async ({
    page,
  }) => {
    await preparePage(page, theme)
    await mockTeamPage(page, 'participant', () => readiness('participant', CHECKLISTS.participant))
    await gotoReady(page, '/teams/team-1', theme)
    const button = page.getByRole('button', { name: 'Get help' })
    await button.focus()
    await page.keyboard.press('Enter')
    const drawer = page.getByRole('dialog', { name: 'Get help' })
    await expect(drawer).toBeVisible()
    await expect(drawer.getByLabel(/What's wrong/)).toBeVisible()
    for (let i = 0; i < 8; i++) {
      await page.keyboard.press('Tab')
      expect(await drawer.evaluate((d) => d.contains(document.activeElement))).toBe(true)
    }
    expect((await scan(page)).violations).toEqual([])
    await page.keyboard.press('Escape')
    await expect(drawer).toBeHidden()
    await expect(button).toBeFocused()
  })
}

test('screen readers: landmarks, one h1, tabs named, sections are named regions', async ({
  page,
}) => {
  await preparePage(page, 'dark')
  await mockTeamPage(page, 'leader', () => readiness('leader', CHECKLISTS.leader))
  await gotoReady(page, '/teams/team-1', 'dark')
  const main = page.getByRole('main')
  await expect(main.getByRole('heading', { level: 1 })).toHaveText('Lamplight')
  await expect(main.getByRole('heading', { level: 1 })).toHaveCount(1)
  await expect(main.getByRole('navigation', { name: 'Breadcrumb' })).toBeVisible()
  await expect(main.getByRole('tablist', { name: 'Team page' })).toBeVisible()
  await expect(main.getByRole('tabpanel', { name: 'Overview' })).toBeVisible()
  await expect(main.getByRole('region', { name: 'Your next step' })).toBeVisible()
  await expect(main.getByRole('region', { name: 'Your team at a glance' })).toBeAttached()
  await expect(main.getByRole('region', { name: 'Your checklist' })).toBeVisible()
  // The checklist says each item's state in words, not only with an icon.
  await expect(page.getByRole('list', { name: 'Your checklist' })).toContainText(/To do|Done/)
  // No heading level is skipped.
  const levels = await main
    .locator('h1, h2, h3, h4')
    .evaluateAll((hs) => hs.filter((h) => h.checkVisibility()).map((h) => Number(h.tagName[1])))
  levels.reduce((previous, level) => {
    expect(level).toBeLessThanOrEqual(previous + 1)
    return level
  }, 1)
  await main.getByRole('tab', { name: 'Team' }).click()
  const members = main
    .getByRole('table', { name: 'Team members' })
    .or(main.getByRole('list', { name: 'Team members' }))
  await expect(members).toBeVisible()
  // Daniel's GitHub photo; Lina, with no verified username, keeps her initials.
  await expect(members.locator(`img[src="${AVATAR}"]`)).toHaveCount(1)
  await expect(members.locator('[data-initials="LH"]')).toBeVisible()
})

test('the checklist updates by itself when something changes', async ({ page }) => {
  await preparePage(page, 'dark')
  let stage = 0
  await mockTeamPage(page, 'participant', () =>
    readiness(
      'participant',
      stage === 0
        ? CHECKLISTS.participant
        : [
            ['intake', 'done', 'complete'],
            ['repository', 'done', 'ready'],
            ['deploy', 'waiting', 'never_deployed'],
          ],
    ),
  )
  await page.clock.install()
  await gotoReady(page, '/teams/team-1', 'dark')
  await expect(page.getByText('0 of 3 done').first()).toBeVisible()
  stage = 1
  await page.clock.fastForward(16_000)
  await expect(page.getByText('2 of 3 done').first()).toBeVisible()
  await expect(page.getByText('Nothing for you to do right now.')).toBeVisible()
})

test('the leader’s members table fits a laptop screen without sideways scrolling (#2)', async ({
  page,
}, info) => {
  test.skip(info.project.name !== 'desktop', 'phones show the members as cards')
  await preparePage(page, 'dark')
  await mockTeamPage(page, 'leader', () => readiness('leader', CHECKLISTS.leader))
  const answers = {
    skill_level: 'some',
    roles: ['design'],
    device: null,
    github: null,
    needs: null,
    needs_hidden: false,
    updated_at: null,
  }
  const memberIntake = (user_id: string, display_name: string, extra: object) => ({
    user_id,
    display_name,
    role: 'member',
    is_builder: false,
    status: 'in_progress',
    missing: [],
    attention: [],
    answers,
    ...extra,
  })
  await page.route('**/api/intake/teams/team-1/members', (route) =>
    route.fulfill({
      json: {
        team_id: 'team-1',
        viewer: 'leader',
        needs_visible: true,
        team_open: true,
        members: [
          memberIntake(ME, 'Lina Haddad', { role: 'leader', status: 'complete' }),
          memberIntake('u-daniel', 'Daniel Saad', {
            is_builder: true,
            answers: {
              ...answers,
              device: { key: 'chromebook', label: 'Chromebook', support: 'unsupported' },
              github: { username: 'daniel-saad-builds', verified: false },
            },
            attention: ['github_username'],
          }),
        ],
        counts: { complete: 1, in_progress: 1, not_started: 0, device_flags: 1 },
      },
    }),
  )
  await page.route('**/api/teams/team-1/invites', (route) =>
    route.fulfill({
      json: {
        invites: [
          {
            id: 'inv-1',
            email: 'someone.with.a.long.address@example.org',
            created_at: '2030-01-03T10:00:00Z',
            expires_at: '2030-01-10T10:00:00Z',
          },
        ],
        join_link: null,
      },
    }),
  )
  await page.route('**/api/team-repository/teams/team-1', (route) =>
    route.fulfill({
      json: {
        team_id: 'team-1',
        stage: 'ready',
        environment_state: 'ready',
        can_create: false,
        suggested_name: 'build-night-lamplight',
        repository: null,
        error: null,
        missing_usernames: [],
        members: [
          {
            user_id: 'u-daniel',
            display_name: 'Daniel Saad',
            github_login: 'daniel-saad-builds',
            accepted_login: null,
            status: 'expired',
            can_resend: true,
          },
        ],
        resends_per_day: 3,
      },
    }),
  )
  await gotoReady(page, '/teams/team-1?tab=team', 'dark')
  const region = page.getByRole('region', { name: 'Team members' })
  await expect(region.getByRole('columnheader', { name: /GitHub/ })).toBeVisible()
  const overflow = await region.evaluate((el) => el.scrollWidth - el.clientWidth)
  expect(overflow).toBeLessThanOrEqual(0)
})

test('the Creator install steps are numbered 1 to 4 (#27)', async ({ page }) => {
  await preparePage(page, 'dark')
  await mockTeamPage(page, 'builder', () => readiness('builder', CHECKLISTS.builder))
  await gotoReady(page, '/teams/team-1?tab=build', 'dark')
  const steps = page
    .getByRole('region', { name: 'Creator on your laptop' })
    .getByRole('listitem')
    .filter({ visible: true })
  await expect(steps.first()).toBeVisible()
  // Every step is a list item, so each shows its own number.
  const displays = await page
    .locator('[data-section="install-claude"] ol > li')
    .evaluateAll((lis) =>
      lis.filter((li) => li.checkVisibility()).map((li) => getComputedStyle(li).display),
    )
  expect(displays).toEqual(['list-item', 'list-item', 'list-item', 'list-item'])
})
