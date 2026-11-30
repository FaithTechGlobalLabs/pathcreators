import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axe } from '../../test/axe'
import { healthyResponse, stubFetch } from '../../test/utils'
import { HealthPage } from './HealthPage'

afterEach(() => {
  vi.unstubAllGlobals()
})

function renderHome() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const router = createMemoryRouter(
    [
      { path: '/', element: <HealthPage /> },
      { path: '/how-this-was-built', element: <h1>How this was built</h1> },
    ],
    { initialEntries: ['/'] },
  )
  const view = render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
  return { ...view, router }
}

describe('HealthPage', () => {
  it('links to how PathCreators was built, and the link works from the keyboard', async () => {
    stubFetch(healthyResponse)
    const { container, router } = renderHome()
    const link = screen.getByRole('link', { name: 'How PathCreators was built' })
    expect(link).toHaveAttribute('href', '/how-this-was-built')
    expect(await axe(container)).toHaveNoViolations()

    const user = userEvent.setup()
    link.focus()
    expect(link).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(router.state.location.pathname).toBe('/how-this-was-built')
  })

  it('shows the link even when the API cannot be reached', () => {
    stubFetch({}, 502)
    renderHome()
    expect(screen.getByRole('link', { name: 'How PathCreators was built' })).toBeVisible()
  })
})
