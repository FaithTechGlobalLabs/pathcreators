import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { axe } from '../../test/axe'
import { ThemeScope } from '../../theme/ThemeScope'
import { ThemeProvider } from '../../theme/ThemeProvider'
import { Button } from './button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from './dropdown-menu'
import {
  Sheet,
  SheetBody,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from './sheet'
import { toast } from './toast'
import { Toaster } from './toaster'
import { Tooltip } from './tooltip'

function Menu({ onRename = vi.fn(), onRemove = vi.fn() }) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline">Team actions</Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent>
        <DropdownMenuItem onSelect={onRename}>Rename</DropdownMenuItem>
        <DropdownMenuItem variant="destructive" onSelect={onRemove}>
          Remove
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

describe('<DropdownMenu>', () => {
  it('opens from the keyboard, moves with arrows, selects with Enter and returns focus', async () => {
    const user = userEvent.setup()
    const onRemove = vi.fn()
    render(<Menu onRemove={onRemove} />)
    const trigger = screen.getByRole('button', { name: 'Team actions' })
    trigger.focus()
    await user.keyboard('{Enter}')
    const menu = await screen.findByRole('menu')
    expect(within(menu).getAllByRole('menuitem')).toHaveLength(2)
    await waitFor(() => {
      expect(within(menu).getByRole('menuitem', { name: 'Rename' })).toHaveFocus()
    })
    await user.keyboard('{ArrowDown}')
    expect(within(menu).getByRole('menuitem', { name: 'Remove' })).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(onRemove).toHaveBeenCalledOnce()
    await waitFor(() => {
      expect(trigger).toHaveFocus()
    })
  })

  it('closes on Escape; destructive items are marked; quiet hover, raised surface', async () => {
    const user = userEvent.setup()
    render(<Menu />)
    await user.click(screen.getByRole('button', { name: 'Team actions' }))
    const menu = await screen.findByRole('menu')
    expect(menu).toHaveClass('bg-surface-raised', 'shadow-e1')
    const remove = within(menu).getByRole('menuitem', { name: 'Remove' })
    expect(remove).toHaveAttribute('data-variant', 'destructive')
    expect(within(menu).getByRole('menuitem', { name: 'Rename' })).toHaveClass(
      'data-highlighted:bg-hover',
    )
    expect(await axe(document.body)).toHaveNoViolations()
    await user.keyboard('{Escape}')
    await waitFor(() => {
      expect(screen.queryByRole('menu')).toBeNull()
    })
  })
})

function HelpSheet({ side }: { side?: 'left' | 'right' | 'bottom' }) {
  return (
    <Sheet>
      <SheetTrigger asChild>
        <Button>Ask for help</Button>
      </SheetTrigger>
      <SheetContent side={side} size="lg">
        <SheetHeader>
          <SheetTitle>Ask for help</SheetTitle>
          <SheetDescription>A mentor sees this soon.</SheetDescription>
        </SheetHeader>
        <SheetBody>
          <input aria-label="What do you need?" />
        </SheetBody>
        <SheetFooter>
          <SheetClose asChild>
            <Button variant="outline">Cancel</Button>
          </SheetClose>
          <Button>Send</Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  )
}

describe('<Sheet>', () => {
  it('is a named modal dialog on a scrim that traps focus and closes on Escape', async () => {
    const user = userEvent.setup()
    render(<HelpSheet />)
    const trigger = screen.getByRole('button', { name: 'Ask for help' })
    await user.click(trigger)
    const sheet = await screen.findByRole('dialog', { name: 'Ask for help' })
    expect(sheet).toHaveAccessibleDescription('A mentor sees this soon.')
    expect(sheet).toHaveAttribute('data-side', 'right')
    expect(sheet).toHaveClass('sm:max-w-140', 'bg-surface-raised')
    expect(document.querySelector('[data-slot=sheet-overlay]')).toHaveClass('bg-scrim')
    expect(sheet).toContainElement(document.activeElement as HTMLElement)
    expect(await axe(document.body)).toHaveNoViolations()
    await user.keyboard('{Escape}')
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull()
    })
    expect(trigger).toHaveFocus()
  })

  it('opens from the left for navigation and has a named close button', async () => {
    const user = userEvent.setup()
    render(<HelpSheet side="left" />)
    await user.click(screen.getByRole('button', { name: 'Ask for help' }))
    const sheet = await screen.findByRole('dialog')
    expect(sheet).toHaveAttribute('data-side', 'left')
    await user.click(within(sheet).getByRole('button', { name: 'Close' }))
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull()
    })
  })

  it('keeps the theme of the ThemeScope it was opened from', async () => {
    const user = userEvent.setup()
    render(
      <ThemeScope theme="light">
        <HelpSheet />
      </ThemeScope>,
    )
    await user.click(screen.getByRole('button', { name: 'Ask for help' }))
    expect(await screen.findByRole('dialog')).toHaveClass('light')
  })
})

describe('<Toaster>', () => {
  it('announces toasts in a polite live region', async () => {
    render(
      <ThemeProvider defaultTheme="dark">
        <Toaster />
      </ThemeProvider>,
    )
    act(() => {
      toast.success('Team name saved')
    })
    const message = await screen.findByText('Team name saved')
    const region = message.closest('[aria-live]')
    expect(region).toHaveAttribute('aria-live', 'polite')
    expect(screen.getByRole('region', { name: /Notifications/ })).toBeInTheDocument()
  })
})

describe('<Tooltip>', () => {
  it('shows its label on keyboard focus and describes the trigger', async () => {
    const user = userEvent.setup()
    render(
      <Tooltip content="Search teams" delayDuration={0}>
        <Button size="icon" aria-label="Search teams">
          S
        </Button>
      </Tooltip>,
    )
    await user.tab()
    expect(await screen.findByRole('tooltip')).toHaveTextContent('Search teams')
  })

  it('renders only the trigger when disabled', () => {
    render(
      <Tooltip content="Hidden" disabled>
        <Button>Plain</Button>
      </Tooltip>,
    )
    expect(screen.getByRole('button', { name: 'Plain' })).not.toHaveAttribute('data-state')
  })
})
