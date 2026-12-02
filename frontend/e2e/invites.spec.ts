import { expect, test, type Page, type Route } from '@playwright/test'

import {
  eventManagerSession,
  gotoReady,
  preparePage,
  scan,
  signedOutSession,
  THEMES,
  type Theme,
} from './fixtures'
import { signOut } from './shell-helpers'
import { tabTo } from './key-flows'

/**
 * Invite links and password sign-in (X-8), with the API answered by the test: axe on every new
 * screen in both themes at desktop and phone size; invite → set up → signed in → sign out →
 * password sign-in; the reset flow; a used link; the console's Invite people panel (make, copy,
 * revoke); and the setup form with the keyboard only.
 */
const TOKEN = 'abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG'
const EVENT = '11111111-1111-4111-8111-111111111111'
const PASSWORD = 'lamp river orange kite'
const RULES = "At least 12 characters. A few words you'll remember work well."

const maya = {
  id: 'u-maya',
  email: 'maya@example.org',
  display_name: 'Maya Cohen',
  roles: ['participant'],
  event_roles: [],
}

function preview(overrides: object = {}) {
  return {
    purpose: 'setup',
    email: null,
    role: 'participant',
    role_label: 'Participant',
    event_name: 'Build Night Beirut',
    expires_at: '2030-03-10T18:00:00Z',
    password_rules: RULES,
    password_min_length: 12,
    password_max_length: 128,
    ...overrides,
  }
}

/** A tiny stand-in for the API: who is signed in, and Maya's password once she sets one. */
async function mockAccounts(page: Page, linkPreview: object | null) {
  const state = { signedIn: false, password: null as string | null, used: false }
  const session = () =>
    state.signedIn
      ? { authenticated: true, user: maya, csrf_token: 'e2e-csrf', dev_login: false }
      : signedOutSession
  const signIn = (route: Route) => {
    state.signedIn = true
    return route.fulfill({ json: { ...session(), next: null, switched_from: null } })
  }
  await page.route('**/api/auth/session', (route) => route.fulfill({ json: session() }))
  await page.route('**/api/auth/invite/preview', (route) =>
    linkPreview && !state.used
      ? route.fulfill({ json: linkPreview })
      : route.fulfill({
          status: 404,
          json: { detail: { code: 'invalid_invite', message: 'This link does not work.' } },
        }),
  )
  await page.route('**/api/auth/invite/accept', (route) => {
    const body = route.request().postDataJSON() as { password: string; token: string }
    expect(body.token).toBe(TOKEN)
    state.password = body.password
    state.used = true
    return signIn(route)
  })
  await page.route('**/api/auth/sign-out', (route) => {
    state.signedIn = false
    return route.fulfill({ json: signedOutSession })
  })
  await page.route('**/api/auth/sign-in/password', (route) => {
    const body = route.request().postDataJSON() as { email: string; password: string }
    if (body.email === maya.email && body.password === state.password) return signIn(route)
    return route.fulfill({
      status: 400,
      json: { detail: { code: 'invalid_credentials', message: "They don't match." } },
    })
  })
  return state
}

async function prepare(page: Page, theme: Theme, linkPreview: object | null) {
  await preparePage(page, theme, { mockApi: true, session: signedOutSession })
  return mockAccounts(page, linkPreview)
}

for (const theme of THEMES) {
  test.describe(`invite links, ${theme} theme`, () => {
    test('set up your account, with errors showing: no axe violations', async ({ page }) => {
      await prepare(page, theme, preview())
      await gotoReady(page, `/invite#token=${TOKEN}`, theme)
      await expect(page.getByRole('textbox', { name: 'Your name' })).toBeVisible()
      expect(page.url()).not.toContain(TOKEN)
      expect((await scan(page)).violations).toEqual([])
      await page.getByRole('button', { name: 'Set up my account' }).click()
      await expect(page.getByRole('textbox', { name: 'Your name' })).toHaveAttribute(
        'aria-invalid',
        'true',
      )
      expect((await scan(page)).violations).toEqual([])
    })

    test('choose a new password: no axe violations', async ({ page }) => {
      await prepare(page, theme, preview({ purpose: 'reset', email: maya.email, role: null }))
      await gotoReady(page, `/invite#token=${TOKEN}`, theme)
      await expect(page.getByRole('heading', { name: 'Choose a new password' })).toBeVisible()
      await expect(page.getByLabel('New password')).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
    })

    test('a used or expired link: no axe violations', async ({ page }) => {
      await prepare(page, theme, null)
      await gotoReady(page, `/invite#token=${TOKEN}`, theme)
      await expect(page.getByRole('heading', { name: "This link doesn't work" })).toBeVisible()
      await expect(page.getByText(/Ask the person who sent it/)).toBeVisible()
      await expect(page.getByRole('main').getByRole('link', { name: 'Sign in' })).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
    })

    test('sign-in with the password tab: no axe violations', async ({ page }) => {
      await prepare(page, theme, null)
      await gotoReady(page, '/sign-in', theme)
      await page.getByRole('tab', { name: 'Password' }).click()
      await expect(page.getByRole('button', { name: 'Forgot password?' })).toBeVisible()
      await page.getByRole('button', { name: 'Sign in' }).click()
      await expect(page.getByRole('alert').first()).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
    })

    test('the console Invite people panel: no axe violations', async ({ page }) => {
      await mockConsole(page, theme)
      await gotoReady(page, '/console/invites', theme)
      await expect(page.getByRole('heading', { name: 'Invite people', level: 1 })).toBeVisible()
      const panel = page.getByRole('main')
      await expect(panel.getByRole('heading', { name: 'Make invite links' })).toBeVisible()
      await expect(panel.getByRole('list', { name: 'Open invite links' })).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
    })
  })
}

test('invite → set up → signed in → sign out → sign in with the password', async ({
  page,
}, testInfo) => {
  const state = await prepare(page, 'dark', preview())
  await page.route('**/api/me/home', (route) =>
    route.fulfill({
      json: { role: 'participant', team: null, other_teams: 0, managed_events: null },
    }),
  )
  await gotoReady(page, `/invite#token=${TOKEN}`, 'dark')
  await page.getByRole('textbox', { name: 'Your name' }).fill('Maya Cohen')
  await page.getByRole('textbox', { name: 'Email address' }).fill(maya.email)
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD)
  await page.getByRole('button', { name: 'Set up my account' }).click()

  await expect(page).toHaveURL(/\/$/)
  await expect(page.getByText('Your account is ready')).toBeVisible() // a toast
  // On no team yet: the welcome says what's next, with the link paste box (#19).
  await expect(
    page.getByRole('heading', {
      name: 'Welcome. Next: register a team, or open a team link from your leader',
    }),
  ).toBeVisible()
  await expect(page.getByRole('textbox', { name: 'Invite link' })).toBeVisible()
  expect(state.signedIn).toBe(true)
  await signOut(page, testInfo, 'Maya Cohen')
  await expect(page.getByRole('heading', { name: 'Sign in to PathCreators' })).toBeVisible()

  await page.getByRole('tab', { name: 'Password' }).click()
  await page.getByRole('textbox', { name: 'Email address' }).fill(maya.email)
  await page.getByRole('textbox', { name: 'Password' }).fill('not the password')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('alert')).toContainText("email and password don't match")
  await page.getByRole('textbox', { name: 'Password' }).fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).toHaveURL(/\/$/)
  expect(state.signedIn).toBe(true)
})

test('a reset link: choose a new password and land signed in', async ({ page }) => {
  const state = await prepare(page, 'light', preview({ purpose: 'reset', email: maya.email }))
  await gotoReady(page, `/invite#token=${TOKEN}`, 'light')
  const email = page.getByRole('textbox', { name: 'Email address' })
  await expect(email).toHaveValue(maya.email)
  await expect(email).toHaveAttribute('readonly', '')
  await page.getByLabel('New password').fill(PASSWORD)
  const eye = page.getByRole('button', { name: 'Show password' })
  await eye.click()
  await expect(eye).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByLabel('New password')).toHaveAttribute('type', 'text')
  await page.getByRole('button', { name: 'Save and sign in' }).click()
  await expect(page).toHaveURL(/\/$/)
  expect(state.password).toBe(PASSWORD)
})

test('the setup form, with the keyboard only', async ({ page }) => {
  const state = await prepare(page, 'dark', preview())
  await gotoReady(page, `/invite#token=${TOKEN}`, 'dark')
  const name = page.getByRole('textbox', { name: 'Your name' })
  await expect(name).toBeVisible()
  await tabTo(page, name)

  // Submit empty: focus stays in the first field with a problem, which says what is wrong.
  await page.keyboard.press('Enter')
  await expect(name).toBeFocused()
  await expect(name).toHaveAttribute('aria-invalid', 'true')
  // Several problems: a summary above the form lists them, focus stays in the field.
  await expect(page.getByRole('group', { name: 'Fix these to continue' })).toBeVisible()

  await page.keyboard.type('Maya Cohen')
  await page.keyboard.press('Tab')
  await page.keyboard.type(maya.email)
  await page.keyboard.press('Tab')
  await expect(page.getByLabel('Password', { exact: true })).toBeFocused()
  await page.keyboard.type(PASSWORD)
  // One password field (no "type it again"); the eye toggle is the next Tab stop.
  await page.keyboard.press('Tab')
  await expect(page.getByRole('button', { name: 'Show password' })).toBeFocused()
  await page.keyboard.press('Space')
  await expect(page.getByLabel('Password', { exact: true })).toHaveAttribute('type', 'text')
  await page.keyboard.press('Tab')
  await expect(page.getByRole('button', { name: 'Set up my account' })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/\/$/)
  expect(state.password).toBe(PASSWORD)
})

// --- the console panel --------------------------------------------------------------------------

const URL = `http://127.0.0.1:5173/invite#token=${TOKEN}`

function listedLink() {
  return {
    id: 'link-1',
    purpose: 'setup',
    role: 'participant',
    role_label: 'Participant',
    event_id: EVENT,
    event_name: 'Build Night Beirut',
    email: maya.email,
    created_by_name: 'Sam Event',
    created_at: '2030-03-01T10:00:00Z',
    expires_at: '2030-03-08T10:00:00Z',
    used_at: null,
    used_by_name: null,
    revoked_at: null,
    status: 'open',
  }
}

async function mockConsole(page: Page, theme: Theme, { asAdmin = true } = {}) {
  const admin = {
    ...eventManagerSession,
    user: {
      ...eventManagerSession.user,
      roles: asAdmin ? ['admin', 'event-manager', 'participant'] : ['event-manager', 'participant'],
    },
  }
  await preparePage(page, theme, { session: admin })
  const state = { links: [listedLink()], revoked: 0 }
  await page.route('**/api/events', (route) =>
    route.fulfill({
      json: [
        {
          id: EVENT,
          name: 'Build Night Beirut',
          status: 'upcoming',
          timezone: 'UTC',
          starts_at: '2030-03-10T16:00:00Z',
          ends_at: '2030-03-10T22:00:00Z',
        },
      ],
    }),
  )
  await page.route('**/api/invites?*', (route) =>
    route.fulfill({ json: { links: state.links, can_make_manager_links: true } }),
  )
  await page.route('**/api/invites', (route) =>
    route.request().method() === 'POST'
      ? route.fulfill({ status: 201, json: { links: [{ ...listedLink(), id: 'new', url: URL }] } })
      : route.fulfill({ json: { links: state.links, can_make_manager_links: true } }),
  )
  await page.route('**/api/invites/link-1/revoke', (route) => {
    state.revoked += 1
    state.links = []
    return route.fulfill({ json: { ...listedLink(), status: 'revoked' } })
  })
  return state
}

test('console: make a link, copy it, revoke an open one', async ({ page, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  const state = await mockConsole(page, 'light')
  await gotoReady(page, '/console/invites', 'light')
  const panel = page.getByRole('main')
  await panel.getByRole('textbox', { name: 'Their email address' }).fill(maya.email)
  await panel.getByRole('button', { name: 'Make the link' }).click()
  await expect(panel.getByText('Copy this link now.')).toBeVisible()
  await expect(panel.getByTestId('invite-url')).toHaveValue(URL)
  await panel.getByRole('button', { name: 'Copy link' }).click()
  await expect(page.getByText('Copied. Paste it into a private message to them.')).toBeVisible()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(URL)
  expect((await scan(page)).violations).toEqual([])
  await panel.getByRole('button', { name: "I've copied them" }).click()
  await expect(panel.getByTestId('invite-url')).toHaveCount(0)

  await panel.getByRole('button', { name: /^Revoke the link for maya/ }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Revoke the link' }).click()
  await expect(panel.getByText('Links you make show here until someone uses them.')).toBeVisible()
  expect(state.revoked).toBe(1)
})

test('console: an event manager makes a reset link for a participant of their event (#18)', async ({
  page,
}) => {
  await mockConsole(page, 'dark', { asAdmin: false })
  let sent: unknown = null
  await page.route('**/api/invites/reset', (route) => {
    sent = route.request().postDataJSON()
    return route.fulfill({
      status: 201,
      json: { ...listedLink(), purpose: 'reset', role: null, role_label: null, url: URL },
    })
  })
  await gotoReady(page, '/console/invites', 'dark')
  const section = page.getByRole('region', { name: "Reset someone's password" })
  await expect(section.getByText(/For participants of this event/)).toBeVisible()
  await section.getByRole('textbox').fill(maya.email)
  await section.getByRole('button', { name: 'Make a reset link' }).click()
  await expect(section.getByTestId('invite-url')).toHaveValue(URL)
  expect(sent).toEqual({ email: maya.email, event_id: EVENT })
  expect((await scan(page)).violations).toEqual([])
})
