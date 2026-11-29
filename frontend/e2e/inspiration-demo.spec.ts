import { execFileSync } from 'node:child_process'
import { mkdirSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { expect, test, type APIRequestContext, type Browser, type Page } from '@playwright/test'

import { scan } from './fixtures'

/**
 * E10.S3 demo, against a running local stack whose API talks to the fake Mobbin: Maya, a
 * participant (not a builder), signs in, opens her team page, searches "donation flow" in
 * "Design inspiration" and sees Mobbin's flows (images straight from the fake Mobbin's host),
 * then keeps searching until her team's design quota (3) is used up and reaches the quota
 * message. Run the web app as the production build:
 *
 *   cd backend && uv run python -m tests.fakes.mobbin --port 59630 &      # prints the env below
 *   COMPOSE_PROJECT_NAME=pc-e10s3 PC_POSTGRES_PORT=59620 PC_REDIS_PORT=59621 \
 *   PC_MAILPIT_SMTP_PORT=59622 PC_MAILPIT_UI_PORT=59623 PC_API_PORT=59624 PC_WEB_PORT=59625 \
 *   PATHCREATORS_MOBBIN_API_URL=http://127.0.0.1:59630 PATHCREATORS_MOBBIN_MODE=real \
 *   PATHCREATORS_SECRETS_DIR="$PWD/.secrets:$PWD/.run/fakemobbin/secrets" just up
 *   cd frontend && pnpm exec vite build --outDir /tmp/pc-e10s3-dist && \
 *     PC_API_URL=http://127.0.0.1:59624 pnpm exec vite preview --outDir /tmp/pc-e10s3-dist --port 59626 &
 *   PC_E2E_BASE_URL=http://127.0.0.1:59626 PC_E2E_MAILPIT_URL=http://127.0.0.1:59623 \
 *     just frontend::e2e e2e/inspiration-demo.spec.ts --project=desktop
 *
 * Run it from the checkout that started the stack (the seed reads its .secrets/database_url).
 * PC_DEMO_SCREENSHOTS=<dir> saves a screenshot at each stage. The API half of the same demo
 * (with Claude Code's searches sharing the quota) is
 * backend/tests/db/test_inspiration.py::test_demo_participant_searches_donation_flow_then_reaches_the_quota.
 */
const baseURL = process.env.PC_E2E_BASE_URL ?? ''
const mailpit = process.env.PC_E2E_MAILPIT_URL ?? ''
const shots = process.env.PC_DEMO_SCREENSHOTS ?? ''
const here = dirname(fileURLToPath(import.meta.url))
const backendDir = join(here, '..', '..', 'backend')
const seedScript = join(here, 'inspiration-demo', 'seed.py')

test.skip(
  !baseURL || !mailpit,
  'set PC_E2E_BASE_URL and PC_E2E_MAILPIT_URL to run the demo against a running stack',
)
test.describe.configure({ timeout: 120_000 })

function seed(...args: string[]): Record<string, string> {
  const out = execFileSync('uv', ['run', '--frozen', '--quiet', 'python', seedScript, ...args], {
    cwd: backendDir,
    stdio: ['ignore', 'pipe', 'inherit'],
  })
  const last = out.toString().trim().split('\n').pop() ?? '{}'
  return JSON.parse(last) as Record<string, string>
}

async function signInCode(request: APIRequestContext, to: string, since: number): Promise<string> {
  let code = ''
  await expect
    .poll(
      async () => {
        const res = await request.get(`${mailpit}/api/v1/search`, {
          params: { query: `to:"${to}"` },
        })
        const { messages } = (await res.json()) as {
          messages: { Subject: string; Created: string }[]
        }
        const mail = messages.find(
          (m) =>
            /is your PathCreators sign-in code$/.test(m.Subject) &&
            Date.parse(m.Created) >= since - 1000,
        )
        code = mail ? (/\b(\d{6})\b/.exec(mail.Subject)?.[1] ?? '') : ''
        return code
      },
      { timeout: 20_000, message: `a sign-in code for ${to} in Mailpit` },
    )
    .not.toBe('')
  return code
}

async function person(browser: Browser, request: APIRequestContext, email: string) {
  const context = await browser.newContext({ baseURL })
  const page = await context.newPage()
  await page.goto('/sign-in')
  const since = Date.now()
  await page.getByRole('textbox', { name: 'Email address' }).fill(email)
  await page.getByRole('button', { name: 'Email me a code' }).click()
  await page
    .getByRole('textbox', { name: '6-digit code' })
    .fill(await signInCode(request, email, since))
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).not.toHaveURL(/\/sign-in/)
  return page
}

async function shot(page: Page, name: string) {
  if (!shots) return
  mkdirSync(shots, { recursive: true })
  await page.screenshot({ path: `${shots}/${name}.png`, fullPage: true })
}

test('a participant searches "donation flow" on the team page, then reaches the quota message', async ({
  browser,
  request,
}, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'one run of the demo is enough')
  const world = seed('setup', Date.now().toString(36))
  const maya = await person(browser, request, world.participant ?? '')
  await maya.goto(`/teams/${world.team_id ?? ''}`)

  const heading = maya.getByRole('heading', { name: 'Design inspiration', level: 2 })
  await heading.scrollIntoViewIfNeeded()
  const box = maya.locator('section').filter({ has: heading })
  await expect(box.getByText('3 of 3 design searches left for your team.')).toBeVisible()
  expect((await scan(maya)).violations).toEqual([])
  await shot(maya, '1-ready')

  await box.getByLabel('What are you designing?').fill('donation flow')
  await box.getByLabel('Flows (several steps)').check()
  await box.getByRole('button', { name: 'Search' }).click()

  const list = box.getByRole('list', { name: 'Mobbin flows for “donation flow”' })
  await expect(list.getByRole('listitem')).toHaveCount(8)
  const first = list.getByRole('img', { name: /^Donation Flow flow 1, from / })
  await expect(first).toHaveAttribute('src', /^http:\/\/127\.0\.0\.1:\d+\/images\/flow-/)
  await expect
    .poll(() => first.evaluate((img: HTMLImageElement) => img.complete && img.naturalWidth > 0))
    .toBe(true)
  await expect(
    list.getByRole('link', { name: /^View on Mobbin: Donation Flow flow 1/ }),
  ).toHaveAttribute('href', /^https:\/\/mobbin\.com\/flows\//)
  await expect(box.getByRole('link', { name: /^Mobbin/ })).toHaveAttribute(
    'href',
    'https://mobbin.com',
  )
  await expect(box.getByText('2 of 3 design searches left for your team.')).toBeVisible()
  expect((await scan(maya)).violations).toEqual([])
  await shot(maya, '2-donation-flow')

  for (const query of ['donation receipt', 'giving page']) {
    await box.getByLabel('What are you designing?').fill(query)
    await box.getByRole('button', { name: 'Search' }).click()
    await expect(box.getByRole('list', { name: `Mobbin flows for “${query}”` })).toBeVisible()
  }
  const alert = box.getByTestId('inspiration-quota')
  await expect(alert).toBeVisible()
  await expect(alert).toContainText('Design quota reached')
  await expect(alert).toContainText('Your team has used all 3 of its design searches')
  await expect(box.getByRole('button', { name: 'Search' })).toHaveCount(0)
  expect((await scan(maya)).violations).toEqual([])
  await shot(maya, '3-quota-reached')

  // Asking the API again is refused too: the quota holds on the server, not just on the page.
  const session = (await (await maya.request.get(`${baseURL}/api/auth/session`)).json()) as {
    csrf_token: string
  }
  const refused = await maya.request.post(
    `${baseURL}/api/inspiration/teams/${world.team_id ?? ''}/search`,
    { data: { query: 'donation' }, headers: { 'X-CSRF-Token': session.csrf_token } },
  )
  expect(refused.status()).toBe(429)
  expect(((await refused.json()) as { detail: { code: string } }).detail.code).toBe('design_quota')
})
