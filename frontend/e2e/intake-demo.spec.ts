import { execFileSync } from 'node:child_process'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

import {
  expect,
  test,
  type APIRequestContext,
  type Browser,
  type BrowserContext,
  type Page,
} from '@playwright/test'

import { viewports } from '../playwright.config'
import { scan } from './fixtures'

/**
 * E05.S1 demo (with E05.S2's GitHub step), against a running local stack. A builder fills the intake wizard on a phone over
 * two sessions: the first stops after two steps, the second picks up at the laptop step, picks a
 * Chromebook and sees it flagged. The leader adds the project summary and sees it, with everyone's
 * intake status, on the team page.
 *
 *   COMPOSE_PROJECT_NAME=pc-e05s1 PC_POSTGRES_PORT=59301 PC_REDIS_PORT=59302 \
 *   PC_MAILPIT_SMTP_PORT=59303 PC_MAILPIT_UI_PORT=59304 PC_API_PORT=59305 PC_WEB_PORT=59306 just up
 *   PC_E2E_BASE_URL=http://127.0.0.1:59306 PC_E2E_MAILPIT_URL=http://127.0.0.1:59304 \
 *     just frontend::e2e e2e/intake-demo.spec.ts --project=desktop
 *
 * Making the organiser an event manager uses the admin command, so run this from the checkout
 * that started the stack (it reads that checkout's .secrets/database_url).
 */
const baseURL = process.env.PC_E2E_BASE_URL ?? ''
const mailpit = process.env.PC_E2E_MAILPIT_URL ?? ''
const backendDir = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'backend')

test.skip(
  !baseURL || !mailpit,
  'set PC_E2E_BASE_URL and PC_E2E_MAILPIT_URL to run the demo against a running stack',
)
test.describe.configure({ timeout: 180_000 })

interface MailSummary {
  ID: string
  Subject: string
  Created: string
}

/** The newest sign-in code sent to `to` after `since`. */
async function signInCode(request: APIRequestContext, to: string, since: number): Promise<string> {
  let code = ''
  await expect
    .poll(
      async () => {
        const res = await request.get(`${mailpit}/api/v1/search`, {
          params: { query: `to:"${to}"` },
        })
        const { messages } = (await res.json()) as { messages: MailSummary[] }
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

async function signIn(page: Page, request: APIRequestContext, email: string) {
  await page.goto('/sign-in')
  const since = Date.now()
  await page.getByRole('textbox', { name: 'Email address' }).fill(email)
  await page.getByRole('button', { name: 'Email me a code' }).click()
  await expect(page.getByRole('heading', { name: 'Check your email' })).toBeVisible()
  await page
    .getByRole('textbox', { name: 'Digit 1 of 6' })
    .fill(await signInCode(request, email, since))
  // The sixth digit signs in by itself.
  // Signed in once the page leaves /sign-in (the account link hides in the phone menu).
  await expect(page).not.toHaveURL(/\/sign-in/)
}

async function newPerson(browser: Browser, phone = false): Promise<[BrowserContext, Page]> {
  const context = await browser.newContext({
    baseURL,
    ...(phone
      ? { viewport: viewports.phone, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }
      : {}),
  })
  return [context, await context.newPage()]
}

async function csrf(page: Page): Promise<string> {
  const session = (await (await page.request.get('/api/auth/session')).json()) as {
    csrf_token: string
  }
  return session.csrf_token
}

function eventBody(name: string) {
  const starts = new Date(Date.now() + 30 * 24 * 3600 * 1000)
  starts.setUTCSeconds(0, 0)
  const at = (minutes: number) => new Date(starts.getTime() + minutes * 60_000).toISOString()
  return {
    name,
    timezone: 'Asia/Beirut',
    starts_at: at(0),
    ends_at: at(360),
    build_starts_at: at(30),
    window_opens_at: at(0),
    window_closes_at: at(330),
    max_teams: 10,
    max_team_size: 4,
    default_quotas: { ai_tokens: 2_000_000, ai_requests: 2_000, design_requests: 200 },
    spend_cap_usd: 50,
  }
}

test('a builder fills the intake on a phone over two sessions; the leader sees it all', async ({
  browser,
  request,
}, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'one run of the demo is enough')
  const run = Date.now().toString(36)
  const organiser = `sam.organiser+${run}@example.org`
  const leader = `lina.leader+${run}@example.org`
  const builder = `daniel.builder+${run}@example.org`
  const eventName = `Build Night Beirut ${run}`
  const teamName = `Lamplight ${run}`
  const summary = 'An app where our youth group can share prayer requests.'

  // Set-up: an event (by an event manager), a team led by Lina, and a join link.
  const [samContext, sam] = await newPerson(browser)
  await signIn(sam, request, organiser)
  execFileSync(
    'uv',
    [
      'run',
      '--frozen',
      'python',
      '-m',
      'pathcreators.domain.users',
      'grant',
      '--email',
      organiser,
      '--role',
      'event-manager',
    ],
    { cwd: backendDir, stdio: 'pipe' },
  )
  const created = await sam.request.post('/api/events', {
    data: eventBody(eventName),
    headers: { 'X-CSRF-Token': await csrf(sam) },
  })
  expect(created.status(), await created.text()).toBe(201)
  const eventId = ((await created.json()) as { id: string }).id

  const [linaContext, lina] = await newPerson(browser)
  await signIn(lina, request, leader)
  const registered = await lina.request.post('/api/teams', {
    data: { event_id: eventId, name: teamName },
    headers: { 'X-CSRF-Token': await csrf(lina) },
  })
  expect(registered.status(), await registered.text()).toBe(201)
  const teamId = ((await registered.json()) as { id: string }).id
  const link = await lina.request.post(`/api/teams/${teamId}/join-link`, {
    headers: { 'X-CSRF-Token': await csrf(lina) },
  })
  const joinUrl = new URL(((await link.json()) as { url: string }).url)

  // Session 1, on a phone: Daniel joins, says he'll build, and answers two steps.
  const [firstContext, first] = await newPerson(browser, true)
  await signIn(first, request, builder)
  await first.goto(`${joinUrl.pathname}${joinUrl.hash}`)
  await first.getByRole('button', { name: 'Join team' }).click()
  await expect(first.getByText('You’ve joined the team.')).toBeVisible()
  await first.getByRole('checkbox', { name: "I'll build with Creator" }).click()
  await expect(
    first.getByRole('listitem').filter({ hasText: 'Daniel Builder' }).getByText('Builder', {
      exact: true,
    }),
  ).toBeVisible()
  await first.getByRole('link', { name: 'Start your intake' }).click()
  await expect(first.getByRole('heading', { level: 2, name: 'About you' })).toBeVisible()
  await first.getByRole('radio', { name: /I’ve built a little/ }).check()
  await first.getByRole('checkbox', { name: 'Back end' }).click()
  await first.getByRole('checkbox', { name: 'Design' }).click()
  expect((await scan(first)).violations).toEqual([])
  await first.getByRole('button', { name: 'Continue' }).click()
  await expect(first.getByRole('heading', { level: 2, name: 'Your laptop' })).toBeVisible()
  await firstContext.close() // he puts his phone away

  // Session 2, a fresh sign-in: the wizard picks up at the laptop step.
  const [secondContext, second] = await newPerson(browser, true)
  await signIn(second, request, builder)
  await second.goto(`/teams/${teamId}`)
  await expect(second.getByTestId('my-intake')).toContainText('Started')
  await second.getByRole('link', { name: 'Finish your intake' }).click()
  await expect(second.getByRole('heading', { level: 2, name: 'Your laptop' })).toBeVisible()
  // He picks a Chromebook and is told, before saving, that Creator won't run on it.
  await second.getByRole('radio', { name: /Chromebook/ }).check()
  const flag = second.getByTestId('device-flag')
  await expect(flag).toContainText('Creator won’t run on this device.')
  await expect(flag).toContainText('loan laptop')
  expect((await scan(second)).violations).toEqual([])
  await second.getByRole('button', { name: 'Continue' }).click()
  // E05.S2: his GitHub username. The local stack's fake GitHub knows `octo-pcdemo-x9` (see
  // PATHCREATORS_GITHUB_FAKE_USERS); a name it doesn't know is refused.
  await expect(
    second.getByRole('heading', { level: 2, name: 'Your GitHub username' }),
  ).toBeVisible()
  const github = second.getByRole('textbox', { name: /Your GitHub username/ })
  await github.fill('no-such-builder-zz')
  await second.getByRole('button', { name: 'Continue' }).click()
  await expect(second.getByText(/That GitHub username doesn’t exist/)).toBeVisible()
  await github.fill('octo-pcdemo-x9')
  await second.getByRole('button', { name: 'Continue' }).click()
  await expect(
    second.getByRole('heading', { level: 2, name: 'Anything we should know' }),
  ).toBeVisible()
  await second
    .getByRole('textbox', { name: /anything we should know/ })
    .fill('I may need to borrow a laptop.')
  await second.getByRole('button', { name: 'Continue' }).click()
  await expect(second.getByText(/Your intake is complete. Thank you./)).toBeVisible()
  await expect(second.getByTestId('device-flag')).toBeVisible()
  // Nothing scrolls sideways on the phone.
  expect(
    await second.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    ),
  ).toBeLessThanOrEqual(0)
  expect((await scan(second)).violations).toEqual([])
  await second.getByRole('button', { name: 'Finish' }).click()
  await expect(second.getByRole('heading', { level: 2, name: 'You’re all set' })).toBeVisible()
  await second.getByRole('link', { name: 'Go to your team page' }).click()
  // A teammate doesn't see the team's answers.
  await expect(second.getByTestId('my-intake')).toContainText('Done')
  await expect(second.getByTestId('team-intake-status')).toHaveCount(0)

  // The leader adds the project summary...
  await lina.goto(`/teams/${teamId}`)
  await lina.getByRole('link', { name: 'Add a project summary' }).click()
  await expect(lina.getByRole('heading', { name: 'Your team’s project', level: 2 })).toBeVisible()
  await lina.getByRole('textbox', { name: /What does your team plan to build/ }).fill(summary)
  await lina.getByRole('button', { name: 'Continue' }).click()
  await expect(lina.getByRole('heading', { name: 'Check your answers', level: 2 })).toBeVisible()
  // Her own answers are still missing, so the review leads there; the summary is saved.
  await lina.goto(`/teams/${teamId}`)

  // ...and sees it on the team page with everyone's intake status, Daniel's laptop flagged.
  await expect(lina.getByTestId('project-summary')).toContainText(summary)
  const status = lina.getByRole('list', { name: 'Intake status' }).getByRole('listitem')
  await expect(status).toHaveCount(2)
  const daniel = status.filter({ hasText: 'Daniel Builder' })
  await expect(daniel).toContainText('Done')
  await expect(daniel).toContainText('Laptop not supported')
  await expect(status.filter({ hasText: 'Lina Leader' })).toContainText('Not started')
  await expect(lina.getByTestId('team-intake-status')).toContainText(
    '1 of 2 done · 1 laptop needs a plan',
  )
  await daniel.getByText('Daniel Builder').click()
  await expect(daniel).toContainText('I may need to borrow a laptop.')
  expect((await scan(lina)).violations).toEqual([])

  // The event manager sees the same, read-only.
  await sam.goto(`/teams/${teamId}`)
  await expect(sam.getByTestId('project-summary')).toContainText(summary)
  await expect(sam.getByTestId('team-intake-status')).toContainText('1 of 2 done')

  for (const context of [samContext, linaContext, secondContext]) {
    await context.close()
  }
})
