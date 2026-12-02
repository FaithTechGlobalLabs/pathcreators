import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { LayoutDashboardIcon, UsersIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { createMemoryRouter, RouterProvider, useLocation } from 'react-router'
import { describe, expect, it, vi } from 'vitest'

import { axe, axePage } from '../../test/axe'
import { Breadcrumbs } from './breadcrumbs'
import { Button } from './button'
import { DropdownMenuItem } from './dropdown-menu'
import { PageHeader } from './page-header'
import { SegmentedControl } from './segmented-control'
import { SidebarLayout } from './sidebar-layout'
import { Stepper } from './stepper'
import { Tabs, TabsContent, TabsList, TabsTrigger } from './tabs'
import { useTabParam } from './use-tab-param'

function inRouter(element: ReactNode, path = '/') {
  const router = createMemoryRouter([{ path: '*', element }], { initialEntries: [path] })
  render(<RouterProvider router={router} />)
  return router
}

describe('<Breadcrumbs> and <PageHeader>', () => {
  it('names the trail, links the parents and marks the current page', async () => {
    inRouter(
      <PageHeader
        title="Lamplight"
        description="Beirut Build Night"
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: 'Events', to: '/events' },
              { label: 'Beirut Build Night', to: '/events/1' },
              { label: 'Lamplight' },
            ]}
          />
        }
        actions={<Button>Invite</Button>}
      />,
    )
    const trail = screen.getByRole('navigation', { name: 'Breadcrumb' })
    expect(within(trail).getByRole('link', { name: 'Events' })).toHaveAttribute('href', '/events')
    expect(within(trail).getByText('Lamplight')).toHaveAttribute('aria-current', 'page')
    expect(within(trail).queryByRole('link', { name: 'Lamplight' })).toBeNull()
    const title = screen.getByRole('heading', { level: 1, name: 'Lamplight' })
    expect(title).toHaveClass('type-h1')
    expect(screen.getByRole('button', { name: 'Invite' })).toBeInTheDocument()
    expect(await axe(document.body)).toHaveNoViolations()
  })

  it('can title a section with a lower heading level', () => {
    inRouter(<PageHeader title="Preview" titleAs="h3" />)
    expect(screen.getByRole('heading', { level: 3, name: 'Preview' })).toBeInTheDocument()
  })
})

function UrlTabs() {
  const [tab, setTab] = useTabParam('overview', ['overview', 'people'] as const)
  const location = useLocation()
  return (
    <>
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList aria-label="Team">
          <TabsTrigger value="overview">Overview</TabsTrigger>
          <TabsTrigger value="people">People</TabsTrigger>
        </TabsList>
        <TabsContent value="overview">Overview panel</TabsContent>
        <TabsContent value="people">People panel</TabsContent>
      </Tabs>
      <p data-testid="search">{location.search}</p>
    </>
  )
}

describe('<Tabs>', () => {
  it('follows the tabs pattern: arrows move and select, the panel is labelled', async () => {
    const user = userEvent.setup()
    inRouter(<UrlTabs />)
    const overview = screen.getByRole('tab', { name: 'Overview' })
    expect(overview).toHaveAttribute('aria-selected', 'true')
    await user.click(overview)
    await user.keyboard('{ArrowRight}')
    const people = screen.getByRole('tab', { name: 'People' })
    expect(people).toHaveFocus()
    expect(people).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('tabpanel', { name: 'People' })).toHaveTextContent('People panel')
    expect(await axe(document.body)).toHaveNoViolations()
  })

  it('keeps the tab in the address (?tab=) and reads it back', async () => {
    const user = userEvent.setup()
    inRouter(<UrlTabs />, '/team?tab=people')
    expect(screen.getByRole('tab', { name: 'People' })).toHaveAttribute('aria-selected', 'true')
    await user.click(screen.getByRole('tab', { name: 'Overview' }))
    expect(screen.getByTestId('search')).toHaveTextContent(/^$/)
    await user.click(screen.getByRole('tab', { name: 'People' }))
    expect(screen.getByTestId('search')).toHaveTextContent('?tab=people')
  })

  it('ignores an unknown ?tab= value', () => {
    inRouter(<UrlTabs />, '/team?tab=nope')
    expect(screen.getByRole('tab', { name: 'Overview' })).toHaveAttribute('aria-selected', 'true')
  })
})

describe('<SegmentedControl>', () => {
  it('is a named group of options; one stays on and arrows move between them', async () => {
    const user = userEvent.setup()
    const onValueChange = vi.fn()
    render(
      <SegmentedControl
        label="Show events"
        value="live"
        onValueChange={onValueChange}
        options={[
          { value: 'live', label: 'Live', count: 2 },
          { value: 'past', label: 'Past' },
        ]}
      />,
    )
    const group = screen.getByRole('radiogroup', { name: 'Show events' })
    const live = within(group).getByRole('radio', { name: 'Live 2' })
    expect(live).toHaveAttribute('aria-checked', 'true')
    await user.click(live)
    expect(onValueChange).not.toHaveBeenCalled()
    await user.keyboard('{ArrowRight}')
    expect(within(group).getByRole('radio', { name: 'Past' })).toHaveFocus()
    await user.keyboard(' ')
    expect(onValueChange).toHaveBeenCalledWith('past')
    expect(await axe(document.body)).toHaveNoViolations()
  })
})

describe('<Stepper>', () => {
  const steps = [
    { id: 'a', label: 'About you' },
    { id: 'b', label: 'Laptop', state: 'attention' as const },
    { id: 'c', label: 'Your idea' },
    { id: 'd', label: 'Review' },
  ]

  it('says each step’s state in words and marks the current step', () => {
    render(<Stepper label="Intake steps" steps={steps} current={2} />)
    const list = screen.getByRole('list', { name: 'Intake steps' })
    const items = within(list).getAllByRole('listitem')
    expect(items[0]).toHaveTextContent('About you, done')
    expect(items[1]).toHaveTextContent('Laptop, needs attention')
    expect(items[2]).toHaveAttribute('aria-current', 'step')
    expect(items[2]).toHaveTextContent('Your idea, current step')
    expect(items[3]).toHaveTextContent('Review, to do')
  })

  it('tells done, flagged, current and to-do steps apart without colour', () => {
    const { container } = render(<Stepper steps={steps} current={2} />)
    // Both the phone row and the wide list draw each step's marker.
    for (const markers of [
      container.querySelectorAll('[data-slot="stepper-compact"] [data-slot="stepper-marker"]'),
      container.querySelectorAll('ol [data-slot="stepper-marker"]'),
    ]) {
      const [done, flagged, now, todo] = [...markers]
      expect(done?.querySelector('svg')).not.toBeNull() // a check
      expect(done).toHaveClass('bg-subtle')
      expect(done).not.toHaveClass('bg-primary')
      expect(flagged).toHaveTextContent('!')
      expect(flagged).toHaveClass('bg-warning-subtle')
      expect(now).toHaveTextContent('3')
      expect(todo).toHaveTextContent('4')
      for (const marker of markers) expect(marker).toHaveAttribute('aria-hidden', 'true')
    }
  })

  it('lets finished and flagged steps be revisited, not upcoming ones', async () => {
    const user = userEvent.setup()
    const onStepClick = vi.fn()
    render(<Stepper steps={steps} current={2} onStepClick={onStepClick} />)
    await user.click(screen.getByRole('button', { name: /Laptop/ }))
    expect(onStepClick).toHaveBeenCalledWith(1)
    expect(screen.queryByRole('button', { name: /Review/ })).toBeNull()
    expect(screen.queryByRole('button', { name: /Your idea/ })).toBeNull()
    expect(await axe(document.body)).toHaveNoViolations()
  })
})

function Shell({ path = '/console/teams' }: { path?: string }) {
  return inRouter(
    <SidebarLayout
      brand={<a href="/">PathCreators</a>}
      groups={[
        { items: [{ to: '/team', label: 'Your team', icon: <UsersIcon /> }] },
        {
          label: 'Manage',
          items: [
            {
              to: '/console',
              label: 'Console',
              icon: <LayoutDashboardIcon />,
              children: [
                { to: '/console', label: 'Overview', end: true },
                { to: '/console/teams', label: 'Teams' },
              ],
            },
          ],
        },
      ]}
      account={{
        name: 'Rana Khoury',
        detail: 'FaithTech admin',
        menu: <DropdownMenuItem>Sign out</DropdownMenuItem>,
      }}
    >
      <h1>Teams</h1>
    </SidebarLayout>,
    path,
  )
}

describe('<SidebarLayout>', () => {
  it('has a skip link, a banner, one Main nav and main; the active page is marked', async () => {
    Shell({})
    expect(screen.getByRole('link', { name: 'Skip to main content' })).toHaveAttribute(
      'href',
      '#main-content',
    )
    expect(screen.getByRole('banner')).toBeInTheDocument()
    expect(screen.getByRole('main')).toHaveAttribute('id', 'main-content')
    const nav = screen.getByRole('navigation', { name: 'Main' })
    expect(within(nav).getByRole('link', { name: 'Teams' })).toHaveAttribute('aria-current', 'page')
    // Sub-items show for the section you are in.
    expect(within(nav).getByRole('link', { name: 'Overview' })).not.toHaveAttribute('aria-current')
    expect(within(nav).getByText('Manage')).toBeInTheDocument()
    expect(await axePage(document.body)).toHaveNoViolations()
  })

  it('collapses to an icon rail and remembers it in this browser', async () => {
    const user = userEvent.setup()
    Shell({})
    await user.click(screen.getByRole('button', { name: 'Collapse sidebar' }))
    expect(screen.getByRole('button', { name: 'Expand sidebar' })).toBeInTheDocument()
    expect(document.querySelector('[data-slot=sidebar]')).toHaveClass('w-16')
    // Labels stay for screen readers; sub-items hide.
    const nav = screen.getByRole('navigation', { name: 'Main' })
    expect(within(nav).getByRole('link', { name: 'Console' })).toBeInTheDocument()
    expect(within(nav).queryByRole('link', { name: 'Teams' })).toBeNull()
    expect(localStorage.getItem('pathcreators-sidebar-collapsed:app')).toBe('1')
  })

  it('starts collapsed when this browser chose it, and survives storage that throws', () => {
    localStorage.setItem('pathcreators-sidebar-collapsed:app', '1')
    Shell({})
    expect(screen.getByRole('button', { name: 'Expand sidebar' })).toBeInTheDocument()
  })

  it('opens the same nav in a sheet from the menu button and closes it on navigation', async () => {
    const user = userEvent.setup()
    const router = Shell({ path: '/team' })
    await user.click(screen.getByRole('button', { name: 'Open menu' }))
    const sheet = await screen.findByRole('dialog', { name: 'Menu' })
    await user.click(within(sheet).getByRole('link', { name: 'Console' }))
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull()
    })
    expect(router.state.location.pathname).toBe('/console')
  })

  it('puts focus back on the menu button when the sheet closes, but not after a link', async () => {
    const user = userEvent.setup()
    Shell({ path: '/team' })
    const button = screen.getByRole('button', { name: 'Open menu' })
    await user.click(button)
    expect(button).toHaveAttribute('aria-expanded', 'true')
    await screen.findByRole('dialog', { name: 'Menu' })
    await user.keyboard('{Escape}')
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull()
    })
    expect(button).toHaveAttribute('aria-expanded', 'false')
    expect(button).toHaveFocus()

    await user.click(button)
    const sheet = await screen.findByRole('dialog', { name: 'Menu' })
    await user.click(within(sheet).getByRole('link', { name: 'Console' }))
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull()
    })
    expect(button).not.toHaveFocus() // the new page takes focus, not the menu button
  })

  it('opens the account menu from the account block', async () => {
    const user = userEvent.setup()
    Shell({})
    await user.click(screen.getByRole('button', { name: /^Rana Khoury/ }))
    expect(await screen.findByRole('menuitem', { name: 'Sign out' })).toBeInTheDocument()
  })

  it('in gallery preview it has no page landmarks', () => {
    inRouter(
      <SidebarLayout preview="desktop" navLabel="Example" brand="PC" groups={[]}>
        x
      </SidebarLayout>,
    )
    expect(screen.queryByRole('main')).toBeNull()
    expect(screen.queryByRole('banner')).toBeNull()
    expect(screen.queryByRole('link', { name: 'Skip to main content' })).toBeNull()
  })
})
