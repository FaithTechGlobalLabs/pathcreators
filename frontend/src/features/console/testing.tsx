/**
 * Test helpers for console panels: render panels the way the console does (the event loaded
 * once, the dialog host, a router for links and `?team=`), with the API stubbed. Not used by
 * the app.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { Toaster } from 'sonner'

import type { SessionState } from '../../app/auth/session'
import { signedIn, stubApi, type Reply } from '../../app/auth/testing'
import { Console } from './Console'
import { EVENT_STORAGE_KEY } from './layout/console-event'
import type { ConsolePanel } from './registry'

type Routes = Record<string, (init: RequestInit | undefined, url: string) => Reply | Promise<Reply>>

export function renderConsolePanels(
  panels: ConsolePanel[],
  routes: Routes,
  {
    session = signedIn({ roles: ['event-manager'] }),
    path = '/console',
  }: { session?: SessionState; path?: string } = {},
) {
  // The console remembers the last event per browser: start each test without one.
  localStorage.removeItem(EVENT_STORAGE_KEY)
  const mock = stubApi(session, routes)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <main>
          <Console panels={panels} />
        </main>
        <Toaster />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { mock, client, ...view }
}
