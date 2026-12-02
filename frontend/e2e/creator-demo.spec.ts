import { mkdirSync } from 'node:fs'

import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

import { scan } from './fixtures'

/**
 * E06.S1 demo, browser half, against a running local stack. `cli/release/demo.sh` runs it: it
 * seeds an approved team with a builder, installs Creator with the sh one-liner, starts
 * `creator login`, and passes the code it printed here. This test signs the builder in (code
 * from Mailpit), checks the team page shows the install command, then approves the code on
 * /device. Both pages are scanned with axe.
 *
 *   PC_E2E_BASE_URL=… PC_E2E_MAILPIT_URL=… PC_DEMO_BUILDER=… PC_DEMO_TEAM_ID=… \
 *   PC_DEMO_DEVICE_CODE=WDJB-MJHT just frontend::e2e e2e/creator-demo.spec.ts --project=desktop
 */
const baseURL = process.env.PC_E2E_BASE_URL ?? ''
const mailpit = process.env.PC_E2E_MAILPIT_URL ?? ''
const builder = process.env.PC_DEMO_BUILDER ?? ''
const teamId = process.env.PC_DEMO_TEAM_ID ?? ''
const deviceCode = process.env.PC_DEMO_DEVICE_CODE ?? ''
const shots = process.env.PC_DEMO_SCREENSHOTS ?? ''

test.skip(
  !baseURL || !mailpit || !builder || !teamId || !deviceCode,
  'run through cli/release/demo.sh (needs a running stack and a pending creator login)',
)
test.describe.configure({ timeout: 120_000 })

async function signInCode(request: APIRequestContext, to: string): Promise<string> {
  let code = ''
  await expect
    .poll(
      async () => {
        const res = await request.get(`${mailpit}/api/v1/search`, {
          params: { query: `to:"${to}"` },
        })
        const { messages } = (await res.json()) as { messages: { Subject: string }[] }
        const subject = messages.find((m) => /sign-in code$/.test(m.Subject))?.Subject ?? ''
        code = /\b(\d{6})\b/.exec(subject)?.[1] ?? ''
        return code
      },
      { timeout: 20_000, message: `a sign-in code for ${to} in Mailpit` },
    )
    .not.toBe('')
  return code
}

async function shot(page: Page, name: string) {
  if (!shots) return
  mkdirSync(shots, { recursive: true })
  await page.screenshot({ path: `${shots}/${name}.png`, fullPage: true })
}

test('a builder sees the install command and approves creator login', async ({
  page,
  request,
}, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'one run of the demo is enough')

  // The approval link sends a signed-out builder to sign in first, then back to /device.
  await page.goto(`/device#code=${deviceCode}`)
  await expect(page).toHaveURL(/\/sign-in\?next=%2Fdevice$/)
  await page.getByRole('textbox', { name: 'Email address' }).fill(builder)
  await page.getByRole('button', { name: 'Email me a code' }).click()
  await page.getByRole('textbox', { name: 'Digit 1 of 6' }).fill(await signInCode(request, builder))
  // The sixth digit signs in by itself.

  // Back on /device with the code kept: who asks, the code, the team.
  await expect(
    page.getByRole('heading', { name: 'Connect this computer to your team?' }),
  ).toBeVisible()
  await expect(page.getByText(deviceCode, { exact: true })).toBeVisible()
  await expect(page.getByText(/^Creator .* on Linux/)).toBeVisible()
  expect((await scan(page)).violations).toEqual([])
  await shot(page, 'device-approval')

  const approve = page.getByRole('button', { name: 'Approve' })
  await expect(approve).toBeDisabled()
  await page
    .getByRole('checkbox', { name: 'I started this sign-in myself, on my own computer' })
    .click()
  await approve.click()
  await expect(page.getByRole('heading', { name: "You're connected" })).toBeVisible()
  await shot(page, 'device-approved')

  // The team page shows builders the install command for their computer.
  await page.goto(`/teams/${teamId}?tab=build`)
  await expect(page.getByRole('heading', { name: 'Creator on your laptop' })).toBeVisible()
  // Signed in already: the steps are folded under "Install it on another computer".
  const another = page.getByText('Install it on another computer')
  if (await another.isVisible()) await another.click()
  await expect(page.getByText(/curl -fsSL .*\/api\/creator\/install\.sh \| sh/)).toBeVisible()
  await page.getByRole('tab', { name: 'Windows' }).click()
  await expect(page.getByText(/irm .*\/api\/creator\/install\.ps1 \| iex/)).toBeVisible()
  expect((await scan(page)).violations).toEqual([])
  await shot(page, 'team-page-install')
})
