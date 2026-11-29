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

import { scan } from './fixtures'

/**
 * E05.S3 demo, against a running local stack WITH the worker: the console's intake summary
 * flags a team whose builder has no GitHub username; the reminder job, queued for the worker,
 * sends the email, which arrives in Mailpit.
 *
 *   COMPOSE_PROJECT_NAME=pc-e05s3 PC_POSTGRES_PORT=59390 PC_REDIS_PORT=59391 \
 *   PC_MAILPIT_SMTP_PORT=59392 PC_MAILPIT_UI_PORT=59393 PC_API_PORT=59394 PC_WEB_PORT=59395 just up
 *   PC_MAILPIT_SMTP_PORT=59392 just backend::worker        # in another terminal
 *   PC_E2E_BASE_URL=http://127.0.0.1:59395 PC_E2E_MAILPIT_URL=http://127.0.0.1:59393 \
 *     just frontend::e2e e2e/intake-summary-demo.spec.ts --project=desktop
 *
 * Granting the event-manager role and queueing the job use the backend's commands, so run this
 * from the checkout that started the stack (they read that checkout's .secrets/database_url).
 * The backend's version of the same demo, with a throwaway Mailpit, is
 * backend/tests/db/test_intake_summary.py::test_demo_summary_flags_a_missing_username_and_the_reminder_reaches_mailpit.
 */
const baseURL = process.env.PC_E2E_BASE_URL ?? ''
const mailpit = process.env.PC_E2E_MAILPIT_URL ?? ''
const backendDir = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'backend')

test.skip(
  !baseURL || !mailpit,
  'set PC_E2E_BASE_URL and PC_E2E_MAILPIT_URL to run the demo against a running stack (with the worker)',
)
test.describe.configure({ timeout: 180_000 })

interface MailSummary {
  ID: string
  Subject: string
  Created: string
}

async function mailTo(request: APIRequestContext, to: string): Promise<MailSummary[]> {
  const res = await request.get(`${mailpit}/api/v1/search`, { params: { query: `to:"${to}"` } })
  return ((await res.json()) as { messages: MailSummary[] }).messages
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
        const mail = (await mailTo(request, email)).find(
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

async function person(browser: Browser): Promise<[BrowserContext, Page]> {
  const context = await browser.newContext({ baseURL })
  return [context, await context.newPage()]
}

async function call(page: Page, method: string, url: string, data?: object): Promise<unknown> {
  const session = (await (await page.request.get('/api/auth/session')).json()) as {
    csrf_token: string
  }
  const res = await page.request.fetch(url, {
    method,
    data,
    headers: { 'X-CSRF-Token': session.csrf_token },
  })
  expect(res.ok(), `${method} ${url}: ${await res.text()}`).toBe(true)
  return res.json()
}

function backend(...args: string[]) {
  execFileSync('uv', ['run', '--frozen', 'python', '-m', ...args], {
    cwd: backendDir,
    stdio: 'pipe',
  })
}

/** An event five days out: inside the 7-day reminder window. */
function eventBody(name: string) {
  const starts = new Date(Date.now() + 5 * 24 * 3600 * 1000)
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

test('the summary flags a missing GitHub username; the reminder reaches Mailpit', async ({
  browser,
  request,
}, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'one run of the demo is enough')
  const run = Date.now().toString(36)
  const organiser = `sam.organiser+${run}@example.org`
  const leader = `lina.leader+${run}@example.org`
  const builder = `daniel.builder+${run}@example.org`
  const eventName = `Build Night Beirut ${run}`

  // Set-up: an event five days out, Lina's team, and Daniel, a builder with no username yet.
  const [samContext, sam] = await person(browser)
  await signIn(sam, request, organiser)
  backend('pathcreators.domain.users', 'grant', '--email', organiser, '--role', 'event-manager')
  const { id: eventId } = (await call(sam, 'POST', '/api/events', eventBody(eventName))) as {
    id: string
  }
  const [linaContext, lina] = await person(browser)
  await signIn(lina, request, leader)
  const { id: teamId } = (await call(lina, 'POST', '/api/teams', {
    event_id: eventId,
    name: `Lamplight ${run}`,
  })) as { id: string }
  const { url } = (await call(lina, 'POST', `/api/teams/${teamId}/join-link`)) as { url: string }
  const [danielContext, daniel] = await person(browser)
  await signIn(daniel, request, builder)
  const joinUrl = new URL(url)
  await daniel.goto(`${joinUrl.pathname}${joinUrl.hash}`)
  await daniel.getByRole('button', { name: 'Join team' }).click()
  await expect(daniel.getByText('You’ve joined the team.')).toBeVisible()
  await daniel.getByRole('checkbox', { name: "I'll build with Claude Code" }).click()
  await expect(
    daniel.getByRole('listitem').filter({ hasText: 'Daniel Builder' }).getByText('Builder', {
      exact: true,
    }),
  ).toBeVisible()
  await call(daniel, 'PATCH', `/api/intake/teams/${teamId}/me`, {
    skill_level: 'some_experience',
    roles: ['back_end'],
    device_os: 'macos-13-plus',
  })

  // 1. The organiser's console flags Daniel: no GitHub username.
  await sam.goto('/console')
  await expect(sam.getByRole('heading', { name: 'Who is coming', level: 2 })).toBeVisible()
  const picker = sam.getByRole('combobox', { name: 'Event' })
  if (await picker.isVisible()) await picker.selectOption({ label: eventName })
  await expect(sam.getByText(`${eventName} starts`)).toBeVisible()
  const needs = sam.getByRole('list', { name: 'What Daniel Builder needs' })
  await expect(needs.getByText('No GitHub username')).toBeVisible()
  expect((await scan(sam)).violations).toEqual([])

  // 2. Queue the reminder job; the worker runs it.
  backend(
    'pathcreators.jobs',
    'defer',
    'intake.reminders',
    '--payload',
    JSON.stringify({ event_id: eventId }),
  )

  // 3. The email is in Mailpit, leading with the username.
  await expect
    .poll(async () => (await mailTo(request, builder)).map((m) => m.Subject), {
      timeout: 30_000,
      message: 'the reminder in Mailpit (is the worker running?)',
    })
    .toContain(`Add your GitHub username before ${eventName}`)
  const mail = (await mailTo(request, builder)).find((m) => m.Subject.startsWith('Add your'))
  const body = (await (
    await request.get(`${mailpit}/api/v1/message/${mail?.ID ?? ''}`)
  ).json()) as {
    Text: string
  }
  expect(body.Text).toContain('Your GitHub username is still missing')
  expect(body.Text).toContain(`/teams/${teamId}/intake?step=github`)

  await Promise.all([samContext.close(), linaContext.close(), danielContext.close()])
})
