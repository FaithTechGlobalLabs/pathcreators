import { execFileSync } from 'node:child_process'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

import { scan } from './fixtures'

/**
 * E12.S2 demo, against a running local stack: lift a team's quota and suspend a builder from the
 * console, then find both in the audit log viewer.
 *
 *   COMPOSE_PROJECT_NAME=pc-e12s2 PC_POSTGRES_PORT=59800 PC_REDIS_PORT=59801 \
 *   PC_MAILPIT_SMTP_PORT=59802 PC_MAILPIT_UI_PORT=59803 PC_API_PORT=59804 PC_WEB_PORT=59805 just up
 *   PC_E2E_BASE_URL=http://127.0.0.1:59805 PC_E2E_MAILPIT_URL=http://127.0.0.1:59803 \
 *     just frontend::e2e e2e/console-actions-demo.spec.ts --project=desktop
 *
 * The event is seeded with the E12.S1 command (`python -m pathcreators.console_overview
 * seed-demo`), so run this from the checkout that started the stack. Everything after the seed
 * goes through the browser and the real API: the quota change, the suspension and the audit
 * log. The API-level version is
 * backend/tests/db/test_console_actions.py::test_demo_lift_a_quota_and_suspend_a_builder_then_find_both_in_the_audit_log.
 */
const baseURL = process.env.PC_E2E_BASE_URL ?? ''
const mailpit = process.env.PC_E2E_MAILPIT_URL ?? ''
const backendDir = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'backend')

test.skip(
  !baseURL || !mailpit,
  'set PC_E2E_BASE_URL and PC_E2E_MAILPIT_URL to run the demo against a running stack',
)
test.describe.configure({ timeout: 120_000 })

interface MailSummary {
  Subject: string
  Created: string
}

async function signIn(page: Page, request: APIRequestContext, email: string) {
  await page.goto('/sign-in')
  const since = Date.now()
  await page.getByRole('textbox', { name: 'Email address' }).fill(email)
  await page.getByRole('button', { name: 'Email me a code' }).click()
  let code = ''
  await expect
    .poll(
      async () => {
        const res = await request.get(`${mailpit}/api/v1/search`, {
          params: { query: `to:"${email}"` },
        })
        const mail = ((await res.json()) as { messages: MailSummary[] }).messages.find(
          (m) =>
            /is your PathCreators sign-in code$/.test(m.Subject) &&
            Date.parse(m.Created) >= since - 1000,
        )
        code = mail ? (/\b(\d{6})\b/.exec(mail.Subject)?.[1] ?? '') : ''
        return code
      },
      { timeout: 20_000, message: `a sign-in code for ${email}` },
    )
    .not.toBe('')
  await page.getByRole('textbox', { name: 'Digit 1 of 6' }).fill(code)
  // The sixth digit signs in by itself.
  await expect(page).not.toHaveURL(/\/sign-in/)
}

function seed(manager: string, name: string): { event_id: string } {
  const out = execFileSync(
    'uv',
    [
      'run',
      '--frozen',
      'python',
      '-m',
      'pathcreators.console_overview',
      'seed-demo',
      '--manager',
      manager,
      '--name',
      name,
      '--teams',
      '3',
      '--members',
      '3',
    ],
    { cwd: backendDir, stdio: ['ignore', 'pipe', 'pipe'] },
  )
  const last = out.toString().trim().split('\n').at(-1) ?? '{}'
  return JSON.parse(last) as { event_id: string }
}

async function settled(page: Page) {
  await page.mouse.move(0, 0)
  await page.waitForFunction(() =>
    document.getAnimations().every((animation) => animation.playState !== 'running'),
  )
}

test('lift a quota and pause a builder from the console, then find both in the audit log', async ({
  page,
  request,
}, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'one run of the demo is enough')
  const run = Date.now().toString(36)
  const organiser = `sam.organiser+${run}@example.org`
  const eventName = `Actions demo ${run}`

  await signIn(page, request, organiser)
  const { event_id: eventId } = seed(organiser, eventName)

  await page.goto(`/console/teams?event=${eventId}`)
  const table = page.getByRole('table', { name: 'Teams' })
  await expect(table.getByRole('rowheader')).toHaveCount(3)

  // Pick an approved team with an AI quota (the seed approves most teams).
  const overview = (await (
    await page.request.get(`/api/console-overview/events/${eventId}`)
  ).json()) as { teams: { team_name: string; ai: { status: string } }[] }
  const teamName = overview.teams.find((t) => t.ai.status !== 'not_set_up')?.team_name ?? ''
  expect(teamName).not.toBe('')

  // 1. Open the team's drawer: lift its token limit, with a reason. (The budget is already at
  //    the most the spend cap allows once fixed costs are taken off, E13.S3.)
  await table.getByRole('button', { name: teamName, exact: true }).click()
  const manage = page.getByRole('dialog', { name: teamName })
  await manage.getByRole('button', { name: `Change AI quota for ${teamName}` }).click()
  const quota = page.getByRole('dialog', { name: `Change ${teamName}'s AI quota` })
  const tokens = quota.getByRole('spinbutton', { name: /Token limit/ })
  await expect(tokens).not.toHaveValue('')
  const before = Number(await tokens.inputValue())
  const lifted = before + 1_000_000
  await tokens.fill(String(lifted))
  await expect(
    quota.getByText(/Saving stops this quota following the event’s defaults/),
  ).toBeVisible()
  await quota.getByRole('textbox', { name: /Reason/ }).fill('Demo day: more room for the finale')
  await settled(page)
  expect((await scan(page)).violations).toEqual([])
  await quota.getByRole('button', { name: 'Save quota' }).click()
  await expect(manage.getByText(`${teamName}'s AI quota is saved.`)).toBeVisible()

  // 2. Pause one builder's AI access, from their "⋯" in the Members tab.
  await manage.getByRole('tab', { name: 'Members' }).click()
  const members = manage.getByRole('list', { name: `Members of ${teamName}` })
  const menu = members.getByRole('button', { name: /^Actions for / }).first()
  const builder = ((await menu.getAttribute('aria-label')) ?? '').replace('Actions for ', '')
  await menu.click()
  await page.getByRole('menuitem', { name: `Pause AI access for ${builder}` }).click()
  const confirm = page.getByRole('dialog', { name: `Pause AI access for ${builder}?` })
  await confirm.getByRole('textbox', { name: /Reason/ }).fill('Token shared with another team')
  await confirm.getByRole('button', { name: 'Pause AI access' }).click()
  await expect(manage.getByText(`AI access is paused for ${builder}.`)).toBeVisible()
  await expect(
    members.getByRole('listitem').filter({ hasText: builder }).getByText('Paused'),
  ).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(manage).toBeHidden()

  // 3. Both are in the audit log, by this organiser, filtered to the team.
  await page.goto(`/console/audit?event=${eventId}`)
  const filters = page.getByRole('group', { name: 'Filter the audit log' })
  await filters.getByRole('button', { name: /^Team/ }).click()
  await page.getByRole('menuitemradio', { name: teamName }).click()
  const log = page.getByRole('group', { name: 'Audit log entries' }).first()
  const quotaRow = log.locator('ol > li').filter({ hasText: /changed the AI quota/ })
  const pauseRow = log.locator('ol > li').filter({ hasText: /paused a builder's AI access/ })
  await expect(quotaRow).toBeVisible()
  await expect(pauseRow).toBeVisible()
  await expect(
    quotaRow
      .getByText(`${before.toLocaleString('en-US')} → ${lifted.toLocaleString('en-US')}`)
      .first(),
  ).toBeVisible()
  await quotaRow.getByRole('button', { name: 'View details' }).click()
  await expect(quotaRow.getByText('Demo day: more room for the finale')).toBeVisible()
  await expect(pauseRow.getByText(builder)).toBeVisible()
  // The suspension's reason is for managers only: never in the audit log.
  await expect(log.getByText('Token shared with another team')).toHaveCount(0)

  // ... and the "What" filter narrows to one of them.
  await filters.getByRole('button', { name: /^What/ }).click()
  await page.getByRole('menuitemradio', { name: "Paused a builder's AI access" }).click()
  await expect(log.locator('ol > li')).toHaveCount(1)
  await expect(pauseRow).toBeVisible()
  await page.screenshot({
    path: testInfo.outputPath('console-actions-audit-log.png'),
    fullPage: true,
  })
  await settled(page)
  expect((await scan(page)).violations).toEqual([])
})
