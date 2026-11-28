import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { axePage } from '../test/axe'
import { healthyResponse, stubFetch } from '../test/utils'
import { THEME_STORAGE_KEY } from '../theme/theme'
import { AppLayout, MAIN_CONTENT_ID, PATHFINDER_URL } from './AppLayout'

function renderShell(path = '/') {
  const router = createMemoryRouter(
    [
      {
        path: '/',
        element: (
          <AppLayout
            items={[
              { id: 'home', label: 'Home', to: '/', order: 0, end: true },
              { id: 'events', label: 'Events', to: '/events', order: 10 },
            ]}
          />
        ),
        children: [
          { index: true, element: <h1>Home page</h1> },
          { path: 'events', element: <h1>Events page</h1> },
        ],
      },
    ],
    { initialEntries: [path] },
  )
  return { router, ...render(<RouterProvider router={router} />) }
}

beforeEach(() => {
  stubFetch(healthyResponse)
})
afterEach(() => {
  vi.unstubAllGlobals()
})

describe('<AppLayout> (the shell)', () => {
  it('shows the plain-text wordmark and no logo image', () => {
    renderShell()
    const banner = screen.getByRole('banner')
    expect(within(banner).getByRole('link', { name: 'PathCreators' })).toHaveAttribute('href', '/')
    expect(within(banner).queryByRole('img')).not.toBeInTheDocument()
  })

  it('links back to Pathfinder (D-13)', () => {
    renderShell()
    expect(screen.getByRole('link', { name: 'Pathfinder' })).toHaveAttribute('href', PATHFINDER_URL)
    expect(PATHFINDER_URL).toBe('https://pathfinder.faithtech.com')
  })

  it('starts with a skip link to the main content', async () => {
    renderShell()
    await userEvent.tab()
    const skip = screen.getByRole('link', { name: 'Skip to main content' })
    expect(skip).toHaveFocus()
    expect(skip).toHaveAttribute('href', `#${MAIN_CONTENT_ID}`)
    const main = screen.getByRole('main')
    expect(main).toHaveAttribute('id', MAIN_CONTENT_ID)
    expect(main).toHaveAttribute('tabindex', '-1')
  })

  it('marks the current page in the navigation', () => {
    renderShell('/events')
    const nav = within(screen.getByRole('navigation', { name: 'Main' }))
    expect(nav.getByRole('link', { name: 'Events' })).toHaveAttribute('aria-current', 'page')
    expect(nav.getByRole('link', { name: 'Home' })).not.toHaveAttribute('aria-current')
  })

  it('toggles between dark and light and remembers the choice', async () => {
    renderShell()
    expect(document.documentElement).toHaveClass('dark')
    await userEvent.click(screen.getByRole('button', { name: 'Switch to light theme' }))
    expect(document.documentElement).toHaveClass('light')
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe('light')
    await userEvent.click(screen.getByRole('button', { name: 'Switch to dark theme' }))
    expect(document.documentElement).toHaveClass('dark')
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark')
  })

  it('opens and closes the phone menu with the button, a link or Escape', async () => {
    renderShell()
    const menu = screen.getByRole('button', { name: 'Menu' })
    const region = document.getElementById('site-menu')
    expect(menu).toHaveAttribute('aria-controls', 'site-menu')
    expect(menu).toHaveAttribute('aria-expanded', 'false')
    expect(region).toHaveClass('hidden')

    await userEvent.click(menu)
    expect(menu).toHaveAttribute('aria-expanded', 'true')
    expect(region).not.toHaveClass('hidden')

    await userEvent.click(screen.getByRole('link', { name: 'Events' }))
    expect(menu).toHaveAttribute('aria-expanded', 'false')
    expect(screen.getByRole('heading', { name: 'Events page' })).toBeInTheDocument()

    await userEvent.click(menu)
    await userEvent.keyboard('{Escape}')
    expect(menu).toHaveAttribute('aria-expanded', 'false')
    expect(menu).toHaveFocus()
  })

  it('closes the phone menu on browser back and forward', async () => {
    const { router } = renderShell()
    const menu = screen.getByRole('button', { name: 'Menu' })
    await userEvent.click(menu)
    await userEvent.click(screen.getByRole('link', { name: 'Events' }))
    await userEvent.click(menu)
    expect(menu).toHaveAttribute('aria-expanded', 'true')
    await act(() => router.navigate(-1))
    expect(screen.getByRole('heading', { name: 'Home page' })).toBeInTheDocument()
    expect(menu).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(menu)
    await act(() => router.navigate(1))
    expect(screen.getByRole('heading', { name: 'Events page' })).toBeInTheDocument()
    expect(menu).toHaveAttribute('aria-expanded', 'false')
  })

  it('has no axe violations (closed and open menu)', async () => {
    const { container } = renderShell()
    expect(await axePage(container)).toHaveNoViolations()
    await userEvent.click(screen.getByRole('button', { name: 'Menu' }))
    expect(await axePage(container)).toHaveNoViolations()
  })
})
