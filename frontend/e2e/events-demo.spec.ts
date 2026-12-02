import { execFileSync } from 'node:child_process'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { expect, test, type APIRequestContext } from '@playwright/test'

import { scan } from './fixtures'

/**
 * E04.S2 demo, against a running local stack: an event manager creates an event with an
 * oversized team limit, sees the capacity warning, and the audit log has the entry.
 *
 * The API must know the upstream capacity, so start the stack with it:
 *
 *   PATHCREATORS_CAPACITY_AI_TOKENS_PER_HOUR=10000000 \
 *   PATHCREATORS_CAPACITY_AI_REQUESTS_PER_HOUR=10000 \
 *   PATHCREATORS_CAPACITY_AI_CONCURRENT_BUILDERS=100 \
 *   PATHCREATORS_CAPACITY_DESIGN_REQUESTS_PER_HOUR=1000 just up
 *
 *   PC_E2E_BASE_URL=http://127.0.0.1:58173 PC_E2E_MAILPIT_URL=http://127.0.0.1:58026 \
 *     just frontend::e2e e2e/events-demo.spec.ts --project=desktop
 *
 * Making the person an event manager uses the admin command, so run this from the checkout
 * that started the stack (it reads that checkout's .secrets/database_url).
 */
const mailpit = process.env.PC_E2E_MAILPIT_URL
const backendDir = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'backend')

test.skip(
  !process.env.PC_E2E_BASE_URL || !mailpit,
  'set PC_E2E_BASE_URL and PC_E2E_MAILPIT_URL to run the demo against a running stack',
)
test.describe.configure({ timeout: 90_000 })

async function signInCode(request: APIRequestContext, to: string): Promise<string> {
  let code: string | undefined
  await expect
    .poll(
      async () => {
        const res = await request.get(`${mailpit ?? ''}/api/v1/search`, {
          params: { query: `to:"${to}"` },
        })
        const { messages } = (await res.json()) as { messages: { Subject: string }[] }
        code = /\b(\d{6})\b/.exec(messages[0]?.Subject ?? '')?.[1]
        return Boolean(code)
      },
      { timeout: 15_000, message: `a sign-in email to ${to} in Mailpit` },
    )
    .toBe(true)
  return code ?? ''
}

/** A `datetime-local` value `days` from now at `hh:mm` (typed as the event's local time). */
function localInput(days: number, hh: number, mm = 0): string {
  const d = new Date()
  d.setDate(d.getDate() + days)
  d.setHours(hh, mm, 0, 0)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${String(d.getFullYear())}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(hh)}:${pad(mm)}`
}

interface AuditEntry {
  action: string
  actor: { type: string; name: string }
  target_type: string
  target_id: string
  details: Record<string, unknown>
}

test('create an event with an oversized team limit, see the warning, find the audit entry', async ({
  page,
  request,
}, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'one run of the demo is enough')
  const email = `sam.manager+${Date.now().toString()}@example.org`

  // Sign in with the code from the email.
  await page.goto('/sign-in')
  await page.getByRole('textbox', { name: 'Email address' }).fill(email)
  await page.getByRole('button', { name: 'Email me a code' }).click()
  await expect(page.getByRole('heading', { name: 'Check your email' })).toBeVisible()
  await page.getByRole('textbox', { name: 'Digit 1 of 6' }).fill(await signInCode(request, email))
  // The sixth digit signs in by itself. Signed in: the account block names the role.
  await expect(page.getByRole('button', { name: /Participant/ })).toBeVisible()

  // An admin makes them an event manager for every event.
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
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Events' }).click()
  await expect(page.getByRole('heading', { name: 'Events', exact: true })).toBeVisible()
  await page.getByRole('link', { name: 'New event' }).first().click()

  // Fill in the event: a build night 30 days from now, with far too many teams.
  const name = `Build Night Beirut ${Date.now().toString()}`
  await page.getByRole('textbox', { name: /Event name/ }).fill(name)
  await page.getByLabel(/^Time zone/).selectOption('Asia/Beirut')
  await expect(page.getByTestId('time-zone-note')).toContainText('Asia/Beirut')
  await page.getByLabel(/^Starts/).fill(localInput(30, 18))
  await page.getByLabel(/^Building starts/).fill(localInput(30, 18, 30))
  await page.getByLabel(/^Ends/).fill(localInput(30, 23, 45))
  await page.getByLabel(/^AI access opens/).fill(localInput(30, 18))
  await page.getByLabel(/^AI access closes/).fill(localInput(30, 23, 30))
  await page.getByLabel(/^Most teams/).fill('200')
  await page.getByRole('button', { name: 'Create event' }).click()

  // Saved, and the capacity warning shows right away (it never blocks the save).
  await expect(page.getByText('Event created')).toBeVisible()
  await expect(page.getByTestId('capacity-note')).toBeVisible()
  await page.getByRole('tab', { name: 'Budget' }).click()
  const warning = page.getByTestId('capacity-warning')
  await expect(warning).toContainText('may need more than our AI and design accounts')
  // Both kinds of check go over: builders at once (concurrency) and AI tokens per hour.
  await expect(warning).toContainText(
    'Builders using AI at the same time: 1,200 needed, 100 available',
  )
  await expect(warning).toContainText('AI tokens per hour:')
  expect((await scan(page)).violations).toEqual([])
  const eventId = /\/events\/([0-9a-f-]{36})$/.exec(page.url())?.[1]
  expect(eventId, 'the event page URL has the event id').toBeTruthy()

  // The audit log has the create, by this person, with the oversized limit.
  const res = await page.request.get(`/api/events/${eventId ?? ''}/audit`)
  expect(res.status()).toBe(200)
  const { entries } = (await res.json()) as { entries: AuditEntry[] }
  const created = entries.find((entry) => entry.action === 'event.created')
  expect(created).toMatchObject({
    actor: { type: 'user', name: 'Sam Manager' },
    target_type: 'event',
    target_id: eventId,
  })
  expect(created?.details.fields).toMatchObject({ name, max_teams: 200, timezone: 'Asia/Beirut' })
  expect(JSON.stringify(entries)).not.toContain('@')

  // The list shows the warning too.
  await page.getByRole('link', { name: 'Back to events' }).click()
  await expect(page.getByRole('row', { name: new RegExp(name) })).toContainText('Over capacity')
})
