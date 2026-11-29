import { expect, test, type Page } from '@playwright/test'

import { eventManagerSession, gotoReady, preparePage, scan, THEMES } from './fixtures'

/**
 * The team page as one page (E11.S1, TBX-01, TBX-03, TBX-05), with the API answered by the
 * test: for a leader, a builder and a participant, in both themes, at desktop and phone size.
 * Sections come in the order the role needs; the checklist shows the next step and its link
 * moves keyboard focus to the right section; there is no horizontal scrolling on a phone;
 * axe finds nothing. The checklist updating itself is checked by polling a changed answer.
 * The end-to-end demo against a real stack is readiness-demo.spec.ts.
 */

const EVENT = '11111111-1111-4111-8111-111111111111'
const ME = eventManagerSession.user.id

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
        role: 'leader',
        is_builder: false,
        joined_at: '2030-01-02T10:00:00Z',
      },
      {
        user_id: role === 'leader' ? 'u-daniel' : ME,
        display_name: 'Daniel Saad',
        role: 'member',
        is_builder: role !== 'participant',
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

async function headings(page: Page) {
  await expect(page.getByRole('heading', { name: 'Your checklist', level: 2 })).toBeVisible()
  return page.getByRole('main').getByRole('heading', { level: 2 }).allTextContents()
}

const ORDER: Record<Role, string[]> = {
  leader: [
    'Your checklist',
    'Getting started',
    'Approval',
    'Your team',
    'Invite people',
    'Intake and project',
    'Hosting and after the event',
    'Repository',
    'Your app',
    'AI access',
    'AI budget',
    'Brainstorming board',
    'Design inspiration',
    'App logs and errors',
    'Get help',
    'Withdraw your team',
  ],
  builder: [
    'Your checklist',
    'Getting started',
    'Install / connect Claude Code',
    "Your team's code on your computer",
    'Repository',
    'Your app',
    'AI access',
    'AI budget',
    'Brainstorming board',
    'Design inspiration',
    'Approval',
    'Your team',
    'Intake and project',
    'Hosting and after the event',
    'App logs and errors',
    'Get help',
  ],
  participant: [
    'Your checklist',
    'Getting started',
    'Brainstorming board',
    'Design inspiration',
    'Approval',
    'Your team',
    'Intake and project',
    'Hosting and after the event',
    'Repository',
    'Your app',
    'AI access',
    'AI budget',
    'App logs and errors',
    'Get help',
  ],
}

const NEXT: Record<Role, { link: string; lands: string }> = {
  leader: { link: 'Create your repository', lands: 'Repository' },
  builder: { link: 'Finish your intake', lands: 'Intake and project' },
  participant: { link: 'Start your intake', lands: 'Intake and project' },
}

for (const theme of THEMES) {
  for (const role of ['leader', 'builder', 'participant'] as const) {
    test(`${role}, ${theme} theme: one page, in their order, next step by keyboard, no axe violations`, async ({
      page,
    }, testInfo) => {
      await preparePage(page, theme)
      await mockTeamPage(page, role, () => readiness(role, CHECKLISTS[role]))
      await gotoReady(page, '/teams/team-1', theme)
      expect(await headings(page)).toEqual(ORDER[role])

      const checklist = page.getByTestId('readiness')
      const items = checklist.getByRole('list', { name: 'Your checklist' }).getByRole('listitem')
      await expect(items).toHaveCount(CHECKLISTS[role].length)
      if (role === 'participant') {
        await expect(checklist.getByText('Creator on your laptop')).toHaveCount(0)
      }
      expect((await scan(page)).violations).toEqual([])

      // Nothing wider than the screen.
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      )
      expect(overflow).toBeLessThanOrEqual(0)

      // The next step's link, by keyboard: focus lands on the section that does it.
      const link = page.getByTestId('next-step').getByRole('link', { name: NEXT[role].link })
      await link.focus()
      await page.keyboard.press('Enter')
      await expect(page.getByRole('heading', { name: NEXT[role].lands, level: 2 })).toBeFocused()

      if (testInfo.project.name === 'phone') {
        // On a phone the "On this page" list is one closed line until opened.
        const toggle = page.getByText('On this page', { exact: true }).first()
        await toggle.click()
        await expect(
          page.getByRole('navigation', { name: 'On this page' }).getByRole('link', {
            name: 'Get help',
          }),
        ).toBeVisible()
        expect((await scan(page)).violations).toEqual([])
      }
    })
  }
}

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
  await expect(page.getByText('0 of 3 done')).toBeVisible()
  stage = 1
  await page.clock.fastForward(16_000)
  await expect(page.getByText('2 of 3 done')).toBeVisible()
  await expect(page.getByText('Nothing for you to do right now.')).toBeVisible()
})
