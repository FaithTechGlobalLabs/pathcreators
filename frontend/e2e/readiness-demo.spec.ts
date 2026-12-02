import { execFileSync } from 'node:child_process'
import { mkdirSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

import {
  expect,
  test,
  type APIRequestContext,
  type Browser,
  type Locator,
  type Page,
} from '@playwright/test'

import { scan } from './fixtures'

/**
 * E11.S1 demo, against a running local stack: a brand-new participant (Maya) and a brand-new
 * builder (Daniel) follow their team page's checklist. At each stage the checklist shows the
 * right next step; its link takes them to the section that does it; doing it (or the outside
 * world catching up) moves the checklist on by itself, without reloading the page.
 *
 * What happens in our own UI is done in the browser: signing in, the intake wizard (Daniel's
 * GitHub username is checked by the stack's fake GitHub), approving `creator login` on /device
 * (the real device flow, with the token collected over the API as Creator does). What the event
 * manager, the orchestrator, GitHub and the deploy workflow would write is written by
 * `readiness-demo/seed.py`; each of those has its own end-to-end test.
 *
 *   COMPOSE_PROJECT_NAME=pc-e11s1 PC_POSTGRES_PORT=59740 PC_REDIS_PORT=59741 \
 *   PC_MAILPIT_SMTP_PORT=59742 PC_MAILPIT_UI_PORT=59743 PC_API_PORT=59744 PC_WEB_PORT=59745 just up
 *   PC_E2E_BASE_URL=http://127.0.0.1:59745 PC_E2E_MAILPIT_URL=http://127.0.0.1:59743 \
 *     just frontend::e2e e2e/readiness-demo.spec.ts --project=desktop
 *
 * Run it from the checkout that started the stack (the seed reads its .secrets/database_url).
 * PC_DEMO_SCREENSHOTS=<dir> saves a screenshot at each stage.
 */
const baseURL = process.env.PC_E2E_BASE_URL ?? ''
const mailpit = process.env.PC_E2E_MAILPIT_URL ?? ''
const shots = process.env.PC_DEMO_SCREENSHOTS ?? ''
const here = dirname(fileURLToPath(import.meta.url))
const backendDir = join(here, '..', '..', 'backend')
const seedScript = join(here, 'readiness-demo', 'seed.py')

test.skip(
  !baseURL || !mailpit,
  'set PC_E2E_BASE_URL and PC_E2E_MAILPIT_URL to run the demo against a running stack',
)
test.describe.configure({ timeout: 240_000 })

/** The checklist polls every 15 seconds; allow two polls. */
const LIVE = { timeout: 35_000 }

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
    .getByRole('textbox', { name: 'Digit 1 of 6' })
    .fill(await signInCode(request, email, since))
  // The sixth digit signs in by itself.
  await expect(page).not.toHaveURL(/\/sign-in/)
  return page
}

async function shot(page: Page, name: string) {
  if (!shots) return
  mkdirSync(shots, { recursive: true })
  await page.screenshot({ path: `${shots}/${name}.png`, fullPage: true })
}

function checklist(page: Page) {
  return page.getByTestId('readiness')
}

function item(page: Page, key: string): Locator {
  return checklist(page).getByTestId(`readiness-${key}`)
}

/** The Overview's one "Your next step" card: `null` when the checklist has nothing to do. */
async function expectNext(page: Page, title: string | null, options = {}) {
  const next = page.getByTestId('next-step')
  if (title === null) {
    await expect(next).toHaveAttribute('data-kind', /^(nothing|all_done)$/, options)
  } else {
    await expect(next.getByText(title, { exact: true })).toBeVisible(options)
  }
}

/** Follow the next step's link: its tab opens and focus lands on the section that does it. */
async function followNext(page: Page, link: string, section: string) {
  await page.getByTestId('next-step').getByRole('link', { name: link }).click()
  const heading = page.getByRole('heading', { name: section, level: 2 })
  await expect(heading).toBeFocused()
  return page.locator('section', { has: heading })
}

const DEVICE_GRANT = 'urn:ietf:params:oauth:grant-type:device_code'

/** `creator login`, as Creator does it: ask for a code, the builder approves it in the browser,
 * then collect the token. */
async function creatorLogin(page: Page, request: APIRequestContext) {
  const started = await request.post(`${baseURL}/api/creator/device/code`, {
    form: { client_id: 'creator', client_name: 'Creator 0.0.0 on Linux (amd64)' },
  })
  expect(started.status(), await started.text()).toBe(200)
  const { device_code, user_code, interval } = (await started.json()) as {
    device_code: string
    user_code: string
    interval: number
  }
  await page.goto(`/device#code=${user_code}`)
  await page
    .getByRole('checkbox', { name: 'I started this sign-in myself, on my own computer' })
    .click()
  await page.getByRole('button', { name: 'Approve' }).click()
  await expect(page.getByRole('heading', { name: "You're connected" })).toBeVisible()
  await expect
    .poll(
      async () => {
        const res = await request.post(`${baseURL}/api/creator/device/token`, {
          form: { grant_type: DEVICE_GRANT, device_code, client_id: 'creator' },
        })
        return res.status()
      },
      { timeout: 30_000, intervals: [(interval + 1) * 1000] },
    )
    .toBe(200)
}

test('a new participant and a new builder follow the checklist to a live app', async ({
  browser,
  request,
}, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'one run of the demo is enough')
  const tag = Date.now().toString(36)
  const world = seed('setup', tag)
  const teamId = world.team_id ?? ''
  const teamUrl = `/teams/${teamId}`

  // --- Maya, a brand-new participant -------------------------------------------------------
  const maya = await person(browser, request, world.participant ?? '')
  await maya.goto(teamUrl)
  await expect(checklist(maya).getByText('0 of 3 done')).toBeVisible()
  await expect(item(maya, 'creator')).toHaveCount(0) // builder-only items aren't hers
  await expect(item(maya, 'github')).toHaveCount(0)
  await expectNext(maya, 'Your intake')
  expect((await scan(maya)).violations).toEqual([])
  await shot(maya, '1-participant-new')

  const intake = await followNext(maya, 'Start your intake', 'Intake and project')
  await intake.getByRole('link', { name: 'Start your intake' }).click()
  await maya.getByRole('radio', { name: /never built/i }).check()
  await maya.getByRole('checkbox', { name: 'Design' }).click()
  await maya.getByRole('button', { name: 'Continue' }).click()
  await expect(maya.getByRole('heading', { level: 2, name: 'Your laptop' })).toBeVisible()
  await maya.goto(teamUrl)
  await expect(item(maya, 'intake')).toHaveAttribute('data-status', 'done')
  await expect(checklist(maya).getByText('1 of 3 done')).toBeVisible()
  await expect(checklist(maya).getByText('Nothing for you to do right now.')).toBeVisible()
  await shot(maya, '2-participant-intake-done')

  // --- Daniel, a brand-new builder ---------------------------------------------------------
  const daniel = await person(browser, request, world.builder ?? '')
  await daniel.goto(teamUrl)
  await expect(checklist(daniel).getByText('0 of 6 done')).toBeVisible()
  await expectNext(daniel, 'Your intake')
  await expect(item(daniel, 'creator')).toContainText('You can install Creator now')
  await shot(daniel, '3-builder-new')

  const builderIntake = await followNext(daniel, 'Start your intake', 'Intake and project')
  await builderIntake.getByRole('link', { name: 'Start your intake' }).click()
  await daniel.getByRole('radio', { name: /built a little/i }).check()
  await daniel.getByRole('checkbox', { name: 'Back end' }).click()
  await daniel.getByRole('button', { name: 'Continue' }).click()
  await daniel.getByRole('radio', { name: /macOS 13/ }).check()
  await daniel.getByRole('button', { name: 'Continue' }).click()
  // The stack's fake GitHub knows `octo-pcdemo-x9` (PATHCREATORS_GITHUB_FAKE_USERS).
  await daniel.getByRole('textbox', { name: /Your GitHub username/ }).fill('octo-pcdemo-x9')
  await daniel.getByRole('button', { name: 'Continue' }).click()
  await expect(
    daniel.getByRole('heading', { level: 2, name: 'Anything we should know' }),
  ).toBeVisible()
  await daniel.goto(teamUrl)
  await expect(item(daniel, 'intake')).toHaveAttribute('data-status', 'done')
  await expect(item(daniel, 'github')).toHaveAttribute('data-status', 'done')
  await expectNext(daniel, null)
  await expect(
    daniel.getByTestId('next-step').getByText('Nothing for you to do right now.'),
  ).toBeVisible()

  // The event manager approves; the hosting space is set up. Daniel's page moves on by itself.
  seed('approve', teamId)
  await expectNext(daniel, 'Creator on your laptop', LIVE)
  await expect(checklist(daniel).getByTestId('environment')).toHaveText('Ready')
  await shot(daniel, '4-builder-approved')
  await followNext(daniel, 'Install Creator', 'Creator on your laptop')
  await creatorLogin(daniel, request)
  await daniel.goto(teamUrl)
  await expect(item(daniel, 'creator')).toHaveAttribute('data-status', 'done')
  await expect(item(daniel, 'repository')).toContainText('Your team leader creates it next')

  // Lina (the leader) is told to create the repository.
  const lina = await person(browser, request, world.leader ?? '')
  await lina.goto(teamUrl)
  await expectNext(lina, 'Your team’s repository')
  await followNext(lina, 'Create your repository', 'Repository')
  await shot(lina, '5-leader-create-repository')

  // GitHub made it and invited Daniel: his next step is to accept, then to put the app live.
  seed('repo', teamId)
  await expectNext(daniel, 'Your GitHub invitation', LIVE)
  await shot(daniel, '6-builder-invited')
  await followNext(daniel, 'Accept your invitation', "Your team's code on your computer")
  seed('accept', teamId)
  await expectNext(daniel, 'Your app goes live', LIVE)
  await expect(item(daniel, 'invite')).toHaveAttribute('data-status', 'done')

  // The first push deploys, then goes live.
  seed('deploy', teamId, 'in_progress', '1')
  await expect(item(daniel, 'deploy')).toContainText('going live now', LIVE)
  seed('deploy', teamId, 'succeeded', '1')
  await expect(daniel.getByTestId('next-step').getByText('You’re all set.')).toBeVisible(LIVE)
  await expect(checklist(daniel).getByText('6 of 6 done')).toBeVisible()
  expect((await scan(daniel)).violations).toEqual([])
  await shot(daniel, '7-builder-all-done')

  // Maya's page caught up too, without a reload.
  await expect(checklist(maya).getByText('3 of 3 done')).toBeVisible(LIVE)
  await shot(maya, '8-participant-all-done')
})
