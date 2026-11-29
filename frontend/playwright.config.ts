import { execFileSync } from 'node:child_process'

import { defineConfig } from '@playwright/test'

/**
 * Browser tests for the app shell and the component gallery: axe scans in both themes,
 * keyboard and responsive behaviour (E03.S2, NFR-10).
 *
 * By default Playwright builds the app (production CSS and JS, into node_modules/.playwright/dist)
 * and serves it with `vite preview` on PC_E2E_PORT, a free port chosen per run when unset (never a
 * fixed one: parallel runs on one machine would reach each other's server). The tests answer
 * /api/health themselves, so no API or database is needed.
 * Set PC_E2E_BASE_URL to test a stack that is already running instead (screenshots use this).
 */
if (!process.env.PC_E2E_PORT && !process.env.PC_E2E_BASE_URL) {
  // Exported so the worker processes, which load this file again, agree on the port.
  process.env.PC_E2E_PORT = execFileSync(process.execPath, [
    '-e',
    "const s = require('net').createServer(); s.listen(0, '127.0.0.1', () => { console.log(s.address().port); s.close() })",
  ])
    .toString()
    .trim()
}
const port = Number(process.env.PC_E2E_PORT ?? 0)
const externalBaseURL = process.env.PC_E2E_BASE_URL
const baseURL = externalBaseURL ?? `http://127.0.0.1:${port}`
const distDir = 'node_modules/.playwright/dist'

export const viewports = {
  desktop: { width: 1440, height: 900 },
  phone: { width: 390, height: 844 },
} as const

export default defineConfig({
  testDir: './e2e',
  outputDir: './node_modules/.playwright/test-results',
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  workers: process.env.CI ? 2 : 4,
  reporter: [['list']],
  use: {
    baseURL,
    browserName: 'chromium',
    trace: 'retain-on-failure',
  },
  projects: [
    { name: 'desktop', use: { viewport: viewports.desktop } },
    {
      name: 'phone',
      use: { viewport: viewports.phone, isMobile: true, hasTouch: true, deviceScaleFactor: 2 },
    },
  ],
  webServer: externalBaseURL
    ? undefined
    : {
        command: `pnpm exec vite build --logLevel warn --outDir ${distDir} --emptyOutDir && pnpm exec vite preview --outDir ${distDir} --port ${port} --strictPort`,
        url: baseURL,
        // The tests answer the API themselves. Anything they leave unanswered must not reach
        // a dev stack that happens to run on the default API port, so it goes nowhere.
        env: { PC_WEB_PORT: String(port), PC_API_URL: 'http://127.0.0.1:1' },
        reuseExistingServer: false,
        timeout: 60_000,
      },
})
