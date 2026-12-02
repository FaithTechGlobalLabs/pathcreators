/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

import { guidePlugin } from './scripts/guide-plugin.ts'

// Local ports are overridable so PathCreators can share a machine (see root justfile).
const webPort = Number(process.env.PC_WEB_PORT ?? 58173)
const apiTarget = process.env.PC_API_URL ?? `http://127.0.0.1:${process.env.PC_API_PORT ?? 58000}`

// https://vite.dev/config/
export default defineConfig({
  // The user guide at /guide/ (docs/guide, built into public/guide/: scripts/guide-plugin.ts).
  plugins: [react(), tailwindcss(), guidePlugin()],
  server: {
    host: '127.0.0.1',
    port: webPort,
    strictPort: true,
    // Playwright writes screenshots and axe reports under e2e/; don't reload pages for them.
    watch: { ignored: ['**/e2e/**', '**/playwright-report/**', '**/test-results/**'] },
    // The browser only talks to Vite; API calls are proxied, so no CORS is needed locally.
    proxy: {
      '/api': { target: apiTarget, changeOrigin: false },
      '/healthz': { target: apiTarget },
      '/readyz': { target: apiTarget },
    },
  },
  preview: { host: '127.0.0.1', port: webPort, strictPort: true },
  test: {
    environment: 'jsdom',
    // Playwright specs live in e2e/ and run with `just frontend::e2e`.
    include: ['src/**/*.test.{ts,tsx}'],
    setupFiles: ['./src/test/setup.ts'],
    // Styles are not processed in unit tests, but `?raw` CSS imports must keep their text: the
    // theme test compares the generated CSS with docs/brand/tokens.json.
    css: { include: [/\?raw$/] },
    restoreMocks: true,
  },
})
