import { execFileSync } from 'node:child_process'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

import { scan } from './fixtures'

/**
 * E12.S1 demo, against a running local stack: a seeded 50-team event loads on the console in
 * under 3 seconds, filtered to "needs attention".
 *
 *   COMPOSE_PROJECT_NAME=pc-e12s1 PC_POSTGRES_PORT=59720 PC_REDIS_PORT=59721 \
 *   PC_MAILPIT_SMTP_PORT=59722 PC_MAILPIT_UI_PORT=59723 PC_API_PORT=59724 PC_WEB_PORT=59725 just up
 *   PC_E2E_BASE_URL=http://127.0.0.1:59725 PC_E2E_MAILPIT_URL=http://127.0.0.1:59723 \
 *     just frontend::e2e e2e/console-overview-demo.spec.ts --project=desktop
 *
 * Seeding uses the backend's command (`python -m pathcreators.console_overview seed-demo`), so
 * run this from the checkout that started the stack (it reads that checkout's
 * .secrets/database_url). The API-level timing test is
 * backend/tests/db/test_console_overview.py::test_demo_a_seeded_50_team_event_loads_in_under_3_seconds.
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
  await page.getByRole('textbox', { name: '6-digit code' }).fill(code)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).not.toHaveURL(/\/sign-in/)
}

function seed(manager: string, name: string): { event_id: string; needs_attention: number } {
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
    ],
    { cwd: backendDir, stdio: ['ignore', 'pipe', 'pipe'] },
  )
  const last = out.toString().trim().split('\n').at(-1) ?? '{}'
  return JSON.parse(last) as { event_id: string; needs_attention: number }
}

test('a seeded 50-team event loads in under 3 s, filtered to "needs attention"', async ({
  page,
  request,
}, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'one run of the demo is enough')
  const run = Date.now().toString(36)
  const organiser = `sam.organiser+${run}@example.org`
  const eventName = `Console demo ${run}`

  await signIn(page, request, organiser)
  const seeded = seed(organiser, eventName)
  expect(seeded.needs_attention).toBeGreaterThan(0)

  // Open the console on the seeded event and time it until all 50 teams are on screen.
  const started = Date.now()
  await page.goto('/console')
  const picker = page.getByRole('combobox', { name: 'Event' })
  if (await picker.isVisible()) await picker.selectOption({ label: eventName })
  const table = page.getByRole('table', { name: 'Readiness and usage' })
  await expect(table.getByRole('rowheader')).toHaveCount(50, { timeout: 3000 })
  const loadedMs = Date.now() - started
  testInfo.annotations.push({ type: 'console load', description: `${String(loadedMs)} ms` })
  console.log(`console overview, 50 teams, page open to table: ${String(loadedMs)} ms`)
  expect(loadedMs).toBeLessThan(3000)

  // Filter to the teams that need attention: exactly the planted problems.
  await page.getByRole('checkbox', { name: /Only teams that need attention/ }).click()
  await expect(table.getByRole('rowheader')).toHaveCount(seeded.needs_attention)
  await expect(
    page.getByText(`Showing ${String(seeded.needs_attention)} of 50 teams.`),
  ).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('console-overview-needs-attention.png') })
  expect((await scan(page)).violations).toEqual([])

  // A team links to its team page, which a manager can open.
  const first = table.getByRole('rowheader').first().getByRole('link')
  const name = (await first.textContent()) ?? ''
  await first.click()
  await expect(page).toHaveURL(/\/teams\/[0-9a-f-]{36}$/)
  await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible()
})
