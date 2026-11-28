/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Local ports are overridable so PathCreators can share a machine (see root justfile).
const webPort = Number(process.env.PC_WEB_PORT ?? 58173)
const apiTarget = process.env.PC_API_URL ?? `http://127.0.0.1:${process.env.PC_API_PORT ?? 58000}`

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: '127.0.0.1',
    port: webPort,
    strictPort: true,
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
    setupFiles: ['./src/test/setup.ts'],
    css: false,
    restoreMocks: true,
  },
})
