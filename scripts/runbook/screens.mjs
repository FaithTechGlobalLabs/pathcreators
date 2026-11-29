// Screenshots and on-screen wording of the manager's screens during the runbook rehearsal
// (E15.S1), so the runbook names what is really on screen. Reuses the sessions rehearse.py
// signed in (no new sign-in emails). Writes PNGs and a text dump to .run/runbook/screens/<tag>/.
//
//   node scripts/runbook/screens.mjs <tag>        # e.g. after-approval, outage, closed
//
// Needs the Chromium the frontend's browser tests use (`just frontend::setup-e2e`).
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const repo = join(dirname(fileURLToPath(import.meta.url)), '..', '..')
const require = createRequire(join(repo, 'frontend', 'package.json'))
const { chromium } = require('@playwright/test')

const tag = process.argv[2] ?? 'now'
const web = `http://127.0.0.1:${process.env.PC_WEB_PORT ?? '59665'}`
const state = JSON.parse(readFileSync(join(repo, '.run', 'runbook', 'rehearsal.json'), 'utf8'))
const out = join(repo, '.run', 'runbook', 'screens', tag)
mkdirSync(out, { recursive: true })

const domain = 'rehearsal.example.org'
const pages = [
  ['manager', `sam.manager@${domain}`, '/console', 'console'],
  ['manager', `sam.manager@${domain}`, `/events/${state.ids.event}`, 'event'],
  ['manager', `sam.manager@${domain}`, `/teams/${state.ids.Harbor}`, 'team-harbor'],
  ['admin', `alex.admin@${domain}`, '/admin/ai-gateway', 'ai-gateway'],
]

const browser = await chromium.launch()
const dump = []
for (const [, email, path, name] of pages) {
  const cookies = Object.entries(state.cookies[email] ?? {}).map(([n, value]) => ({
    name: n,
    value,
    domain: '127.0.0.1',
    path: '/',
  }))
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  await context.addCookies(cookies)
  const page = await context.newPage()
  await page.goto(`${web}${path}`)
  await page.waitForLoadState('networkidle')
  await page.waitForTimeout(1500)
  await page.screenshot({ path: join(out, `${name}.png`), fullPage: true })
  const headings = await page.locator('h1, h2, h3').allInnerTexts()
  const buttons = await page.getByRole('button').allInnerTexts()
  const text = await page.locator('main').innerText().catch(() => '')
  dump.push({ path, name, headings, buttons: [...new Set(buttons.map((b) => b.trim()))], text })
  await context.close()
}
await browser.close()
writeFileSync(join(out, 'screens.json'), JSON.stringify(dump, null, 1))
for (const d of dump) {
  console.log(`\n# ${d.name} (${d.path})\nheadings: ${d.headings.join(' | ')}\nbuttons: ${d.buttons.join(' | ')}`)
}
