import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, MemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { buildRoutes } from '../../app/router'
import { axe, axePage } from '../../test/axe'
import { healthyResponse, stubFetch } from '../../test/utils'
import { GalleryPage } from './GalleryPage'
import { galleryNav, nav } from './nav'

const sections = [
  'Buttons',
  'Inputs',
  'Forms',
  'Cards',
  'Badges',
  'Progress',
  'Tables',
  'Checklist',
  'Alerts',
  'Empty states',
  'Dialogs',
  // X-10 foundations
  'App shell',
  'Page header',
  'Tabs',
  'Segmented control',
  'Menus and tooltips',
  'Sheets',
  'Avatars',
  'Skeletons',
  'Toasts',
  'Status',
  'Stats',
  'Meters',
  'Stepper',
  'Copy and code',
  'Password and code inputs',
  'Timeline',
  'Error summary',
  'Data table',
  'Action bars',
  'Settings',
  'Focused layout',
  'Error page',
]

/** The gallery's demos use links and the address (breadcrumbs, the shell preview). */
function renderGallery() {
  return render(
    <MemoryRouter initialEntries={['/gallery']}>
      <GalleryPage />
    </MemoryRouter>,
  )
}

beforeEach(() => {
  stubFetch(healthyResponse)
})
afterEach(() => {
  vi.unstubAllGlobals()
})

describe('component gallery', () => {
  it('shows every component section in the dark and the light theme', () => {
    renderGallery()
    for (const [name, theme] of [
      ['Dark theme (default)', 'dark'],
      ['Light theme', 'light'],
    ] as const) {
      const region = screen.getByRole('region', { name })
      expect(region).toHaveClass(theme)
      for (const section of sections) {
        expect(within(region).getByRole('heading', { level: 3, name: section })).toBeInTheDocument()
      }
    }
  })

  it('the demo form explains an empty team name and accepts a filled one', async () => {
    renderGallery()
    const dark = within(screen.getByRole('region', { name: 'Dark theme (default)' }))
    await userEvent.click(dark.getByRole('button', { name: 'Save team' }))
    const name = dark.getByRole('textbox', { name: /Team name/ })
    expect(name).toHaveAttribute('aria-invalid', 'true')
    expect(name).toHaveFocus()
    expect(dark.getByText('Add a team name so your teammates can find you.')).toBeInTheDocument()

    await userEvent.type(name, 'Lamplight')
    await userEvent.click(dark.getByRole('button', { name: 'Save team' }))
    expect(name).not.toHaveAttribute('aria-invalid')
    expect(dark.getByText('Saved. Your team can see the name now.')).toHaveAttribute(
      'role',
      'status',
    )
  })

  it('is reachable at /gallery through the route and nav registries', () => {
    expect(nav).toEqual(galleryNav(true))
    expect(galleryNav(true)).toMatchObject([{ id: 'gallery', to: '/gallery' }])
    const router = createMemoryRouter(buildRoutes(), { initialEntries: ['/gallery'] })
    render(<RouterProvider router={router} />)
    expect(screen.getByRole('heading', { level: 1, name: 'Component gallery' })).toBeInTheDocument()
    expect(
      within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', {
        name: 'Components',
      }),
    ).toHaveAttribute('aria-current', 'page')
  })

  it('is not linked in production builds (the route stays reachable)', () => {
    expect(galleryNav(false)).toEqual([])
  })

  it('has no axe violations on its own', async () => {
    const { container } = renderGallery()
    expect(await axe(container)).toHaveNoViolations()
  })

  it('has no axe violations inside the shell', async () => {
    const router = createMemoryRouter(buildRoutes(), { initialEntries: ['/gallery'] })
    const { container } = render(<RouterProvider router={router} />)
    expect(await axePage(container)).toHaveNoViolations()
  })
})
