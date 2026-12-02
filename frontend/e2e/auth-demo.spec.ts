import { execFileSync } from 'node:child_process'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

import { scan } from './fixtures'
import { accountButton, signOut } from './shell-helpers'

/**
 * E04.S1 demo, against a running local stack (`just up`): sign in with an email address, read
 * the email in Mailpit (code and link), see your name and role, and sign out.
 *
 *   PC_E2E_BASE_URL=http://127.0.0.1:58173 PC_E2E_MAILPIT_URL=http://127.0.0.1:58026 \
 *     just frontend::e2e e2e/auth-demo.spec.ts --project=desktop
 *
 * The role step grants event-manager with the admin command
 * (`python -m pathcreators.domain.users`), so it must run from the checkout that started the
 * stack (it reads that checkout's .secrets/database_url).
 */
const mailpit = process.env.PC_E2E_MAILPIT_URL
const backendDir = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'backend')

test.skip(
  !process.env.PC_E2E_BASE_URL || !mailpit,
  'set PC_E2E_BASE_URL and PC_E2E_MAILPIT_URL to run the demo against a running stack',
)
test.describe.configure({ mode: 'serial', timeout: 60_000 })

interface MailpitSummary {
  ID: string
  To: { Address: string }[]
  Subject: string
}

/** The newest email to `to` that arrived after `after` messages, as text. */
async function readMail(request: APIRequestContext, to: string, after = 0) {
  let found: MailpitSummary | undefined
  await expect
    .poll(
      async () => {
        const res = await request.get(`${mailpit}/api/v1/search`, {
          params: { query: `to:"${to}"` },
        })
        const { messages } = (await res.json()) as { messages: MailpitSummary[] }
        found = messages.length > after ? messages[0] : undefined
        return Boolean(found)
      },
      { timeout: 15_000, message: `an email to ${to} in Mailpit` },
    )
    .toBe(true)
  const res = await request.get(`${mailpit}/api/v1/message/${found?.ID ?? ''}`)
  const message = (await res.json()) as { Subject: string; Text: string }
  const code = /\b(\d{6})\b/.exec(message.Subject)?.[1]
  const link = /(https?:\/\/\S+\/sign-in\/link#token=[\w-]+)/.exec(message.Text)?.[1]
  expect(code, 'code in the subject').toBeTruthy()
  expect(link, 'sign-in link in the body').toBeTruthy()
  return { subject: message.Subject, code: code ?? '', link: link ?? '' }
}

async function requestEmail(page: Page, email: string) {
  await page.goto('/sign-in')
  await page.getByRole('textbox', { name: 'Email address' }).fill(email)
  await page.getByRole('button', { name: 'Email me a code' }).click()
  await expect(page.getByRole('heading', { name: 'Check your email' })).toBeVisible()
}

const email = `demo.builder+${Date.now().toString()}@example.org`

test('sign in with the code from Mailpit, see name and role, change role, sign out', async ({
  page,
  request,
}, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'one run of the demo is enough')

  await requestEmail(page, email)
  const mail = await readMail(request, email)
  expect(mail.subject).toBe(`${mail.code} is your PathCreators sign-in code`)

  await page.getByRole('textbox', { name: '6-digit code' }).fill(mail.code)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).toHaveURL(/\/$/)
  const me = accountButton(page, 'Demo Builder')
  await expect(me).toContainText('Participant')
  const nav = page.getByRole('navigation', { name: 'Main' })
  await expect(nav.getByRole('link', { name: /^Console/ })).toHaveCount(0)
  expect((await scan(page)).violations).toEqual([])

  // An admin makes this person an event manager with the bootstrap command.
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
      email,
      '--role',
      'event-manager',
    ],
    { cwd: backendDir, stdio: 'pipe' },
  )
  await page.reload()
  await expect(me).toContainText('Event manager')
  await nav.getByRole('link', { name: /^Console/ }).click()
  await expect(page.getByRole('heading', { name: 'Event console' })).toBeVisible()

  await signOut(page, testInfo, 'Demo Builder')
  await expect(page.getByText("You've signed out.")).toBeVisible()
  await page.goto('/account')
  await expect(page).toHaveURL(/\/sign-in\?next=%2Faccount$/)
})

test('sign in with the link from Mailpit; the link works once', async ({
  page,
  request,
}, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'one run of the demo is enough')

  const before = (await (
    await request.get(`${mailpit}/api/v1/search`, { params: { query: `to:"${email}"` } })
  ).json()) as { messages: unknown[] }
  await requestEmail(page, email)
  const { link } = await readMail(request, email, before.messages.length)

  await page.goto(link)
  await expect(page.getByRole('heading', { name: 'Sign in to PathCreators' })).toBeVisible()
  expect(page.url()).not.toContain('token=')
  await expect(page.getByTestId('link-email')).toHaveText('d***@example.org')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('button', { name: /Event manager/ })).toBeVisible()

  await signOut(page, testInfo, 'Event manager')
  await expect(page.getByText("You've signed out.")).toBeVisible()
  await page.goto(link)
  await expect(page.getByRole('alert')).toContainText(
    'This sign-in link has expired or was already used.',
  )
})
