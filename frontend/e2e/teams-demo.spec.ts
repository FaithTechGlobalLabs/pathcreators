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
 * E04.S3 demo, against a running local stack: a leader registers a team and invites two people.
 * One joins from the invite email (read from Mailpit), one with the join link, and one marks
 * themselves as a builder. Each person has their own browser. Then the event's audit log is
 * checked.
 *
 *   just up        (or, with this worktree's ports: COMPOSE_PROJECT_NAME=… PC_*_PORT=… just up)
 *   PC_E2E_BASE_URL=http://127.0.0.1:58173 PC_E2E_MAILPIT_URL=http://127.0.0.1:58026 \
 *     just frontend::e2e e2e/teams-demo.spec.ts --project=desktop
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
}

/** The newest email to `to` whose subject matches `subject`. */
async function findMail(
  request: APIRequestContext,
  to: string,
  subject: RegExp,
): Promise<MailSummary> {
  let found: MailSummary | undefined
  await expect
    .poll(
      async () => {
        const res = await request.get(`${mailpit}/api/v1/search`, {
          params: { query: `to:"${to}"` },
        })
        const { messages } = (await res.json()) as { messages: MailSummary[] }
        found = messages.find((m) => subject.test(m.Subject))
        return Boolean(found)
      },
      { timeout: 20_000, message: `an email to ${to} matching ${String(subject)} in Mailpit` },
    )
    .toBe(true)
  return found as MailSummary
}

async function signInCode(request: APIRequestContext, to: string): Promise<string> {
  const mail = await findMail(request, to, /is your PathCreators sign-in code$/)
  return /\b(\d{6})\b/.exec(mail.Subject)?.[1] ?? ''
}

/** Sign in on the sign-in page `page` is already on (or opens it). */
async function signIn(page: Page, request: APIRequestContext, email: string) {
  if (!page.url().includes('/sign-in')) await page.goto('/sign-in')
  await page.getByRole('textbox', { name: 'Email address' }).fill(email)
  await page.getByRole('button', { name: 'Email me a code' }).click()
  await expect(page.getByRole('heading', { name: 'Check your email' })).toBeVisible()
  await page.getByRole('textbox', { name: 'Digit 1 of 6' }).fill(await signInCode(request, email))
  // The sixth digit signs in by itself.
}

/** A path on this stack for a link from the API (the link carries the API's public URL). */
function onThisStack(link: string): string {
  const url = new URL(link)
  return `${url.pathname}${url.hash}`
}

async function newPerson(browser: Browser): Promise<[BrowserContext, Page]> {
  const context = await browser.newContext({ baseURL })
  return [context, await context.newPage()]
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

interface AuditEntry {
  action: string
  team_id: string | null
  details: Record<string, unknown>
}

test('a leader invites two people: one joins by email, one by link, one becomes a builder', async ({
  browser,
  request,
}, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'one run of the demo is enough')
  const run = Date.now().toString(36)
  const organiser = `sam.organiser+${run}@example.org`
  const leader = `lina.leader+${run}@example.org`
  const viaEmail = `maya.member+${run}@example.org`
  const viaLink = `daniel.builder+${run}@example.org`
  const eventName = `Build Night Beirut ${run}`
  const teamName = `Lamplight ${run}`

  // An organiser is made an event manager and sets up the event.
  const [samContext, sam] = await newPerson(browser)
  await signIn(sam, request, organiser)
  // Signed in: the sidebar's navigation is there.
  await expect(
    sam.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Home' }),
  ).toBeVisible()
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
  const session = (await (await sam.request.get('/api/auth/session')).json()) as {
    csrf_token: string
  }
  const created = await sam.request.post('/api/events', {
    data: eventBody(eventName),
    headers: { 'X-CSRF-Token': session.csrf_token },
  })
  expect(created.status(), await created.text()).toBe(201)
  const eventId = ((await created.json()) as { id: string }).id

  // The leader signs in, registers a team and becomes its leader.
  const [linaContext, lina] = await newPerson(browser)
  await signIn(lina, request, leader)
  await lina
    .getByRole('navigation', { name: 'Main' })
    .getByRole('link', { name: 'Your teams' })
    .click()
  await lina.getByRole('link', { name: `Register a team for ${eventName}` }).click()
  await lina.getByRole('textbox', { name: /Team name/ }).fill(teamName)
  await lina.getByRole('button', { name: 'Register team' }).click()
  await expect(lina.getByText('Your team is registered.')).toBeVisible()
  await expect(lina.getByRole('heading', { name: teamName, level: 1 })).toBeVisible()
  await expect(lina.getByText('Waiting for approval')).toBeVisible()
  const teamUrl = lina.url()

  // Invite Maya by email, and make a join link for Daniel (Team tab, Invite teammate).
  await lina.getByRole('tab', { name: 'Team' }).click()
  await lina.getByRole('button', { name: 'Invite teammate' }).click()
  const invite = lina.getByRole('dialog', { name: 'Invite a teammate' })
  await invite.getByRole('textbox', { name: 'Email address' }).fill(viaEmail)
  await invite.getByRole('button', { name: 'Send invite' }).click()
  await expect(invite.getByText(`Invite sent to ${viaEmail}.`)).toBeVisible()
  await invite.getByRole('tab', { name: 'With a link' }).click()
  await invite.getByRole('button', { name: 'Make a join link' }).click()
  const joinLink = await invite.getByRole('textbox', { name: "Your team's join link" }).inputValue()
  await lina.keyboard.press('Escape')
  // Maya waits as a Pending row in the members table.
  await expect(lina.getByRole('rowheader', { name: new RegExp(viaEmail) })).toContainText('Pending')
  expect(joinLink).toMatch(/\/join#token=[A-Za-z0-9_-]+$/)
  expect((await scan(lina)).violations).toEqual([])

  // Maya opens the invite email. It names the event and nothing about the team or the leader.
  const mail = await findMail(request, viaEmail, /invited to join a team/)
  expect(mail.Subject).toContain(eventName)
  const message = (await (await request.get(`${mailpit}/api/v1/message/${mail.ID}`)).json()) as {
    Text: string
  }
  expect(message.Text).not.toContain(teamName)
  expect(message.Text).not.toContain('Lina')
  expect(message.Text).not.toContain(leader)
  const emailLink = /https?:\/\/\S+\/join#token=[A-Za-z0-9_-]+/.exec(message.Text)?.[0] ?? ''
  expect(emailLink, 'a join link in the invite email').toBeTruthy()

  const [mayaContext, maya] = await newPerson(browser)
  await maya.goto(onThisStack(emailLink))
  await expect(maya.getByRole('heading', { name: `Join ${teamName}` })).toBeVisible()
  await expect(maya).toHaveURL(/\/join$/) // the token left the address bar
  expect((await scan(maya)).violations).toEqual([])
  await maya.getByRole('button', { name: 'Sign in to join' }).click()
  await signIn(maya, request, viaEmail)
  // Back on the invite after signing in.
  await maya.getByRole('button', { name: 'Join team' }).click()
  await expect(maya.getByText('You’ve joined the team.')).toBeVisible()
  await maya.getByRole('tab', { name: 'Team' }).click()
  await expect(
    maya.getByRole('table', { name: 'Team members' }).getByRole('rowheader'),
  ).toHaveCount(2)

  // Daniel uses the join link, then marks himself as a builder.
  const [danielContext, daniel] = await newPerson(browser)
  await daniel.goto(onThisStack(joinLink))
  await daniel.getByRole('button', { name: 'Sign in to join' }).click()
  await signIn(daniel, request, viaLink)
  await daniel.getByRole('button', { name: 'Join team' }).click()
  await expect(daniel.getByText('You’ve joined the team.')).toBeVisible()
  await daniel.getByRole('tab', { name: 'Team' }).click()
  await daniel.getByRole('checkbox', { name: "I'll build with Claude Code" }).click()
  const danielRow = daniel.getByRole('row').filter({ hasText: 'Daniel Builder' })
  await expect(danielRow.getByText('Builder', { exact: true })).toBeVisible()
  expect((await scan(daniel)).violations).toEqual([])

  // The leader sees all three, with their roles.
  await lina.goto(`${teamUrl}?tab=team`)
  const members = lina
    .getByRole('table', { name: 'Team members' })
    .getByRole('row')
    .filter({ has: lina.getByRole('rowheader') })
  await expect(members).toHaveCount(3)
  await expect(members.filter({ hasText: 'Lina Leader' })).toContainText('Team leader')
  await expect(members.filter({ hasText: 'Maya Member' })).toContainText('Participant')
  await expect(members.filter({ hasText: 'Daniel Builder' })).toContainText('Builder')
  // Maya's invite was used, so it no longer waits.
  await expect(lina.getByText('Pending', { exact: true })).toHaveCount(0)

  // Every change is in the event's audit log, without anyone's address.
  const res = await sam.request.get(`/api/events/${eventId}/audit`)
  expect(res.status()).toBe(200)
  const { entries } = (await res.json()) as { entries: AuditEntry[] }
  const actions = entries.map((e) => e.action)
  for (const action of [
    'team.registered',
    'team.invite_sent',
    'team.join_link_created',
    'team.member_updated',
  ]) {
    expect(actions, action).toContain(action)
  }
  const joins = entries.filter((e) => e.action === 'team.member_joined')
  expect(joins.map((e) => e.details.via).sort()).toEqual(['email', 'link'])
  expect(JSON.stringify(entries)).not.toContain('@')

  for (const context of [samContext, linaContext, mayaContext, danielContext]) {
    await context.close()
  }
})
