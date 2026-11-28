import { defineConfig } from '@playwright/test'

/**
 * Browser tests for the app shell and the component gallery: axe scans in both themes,
 * keyboard and responsive behaviour (E03.S2, NFR-10).
 *
 * By default Playwright builds the app (production CSS and JS, into node_modules/.playwright/dist)
 * and serves it with `vite preview` on PC_E2E_PORT (scripts/e2e.sh picks a free port). The tests
 * answer /api/health themselves, so no API or database is needed.
 * Set PC_E2E_BASE_URL to test a stack that is already running instead (screenshots use this).
 */
const port = Number(process.env.PC_E2E_PORT ?? 59010)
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
        env: { PC_WEB_PORT: String(port) },
        reuseExistingServer: false,
        timeout: 60_000,
      },
})
