import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { axe } from '../../test/axe'
import { ThemeScope } from '../../theme/ThemeScope'
import { Button } from './button'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from './dialog'

function Example() {
  return (
    <Dialog>
      <DialogTrigger asChild>
        <Button>Leave team</Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Leave Team Lamplight?</DialogTitle>
          <DialogDescription>You can join again later.</DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <DialogClose asChild>
            <Button variant="outline">Stay in team</Button>
          </DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

describe('<Dialog>', () => {
  it('opens a named, described modal and returns focus to the trigger on Escape', async () => {
    render(<Example />)
    const trigger = screen.getByRole('button', { name: 'Leave team' })
    await userEvent.click(trigger)
    const dialog = screen.getByRole('dialog', { name: 'Leave Team Lamplight?' })
    expect(dialog).toHaveAccessibleDescription('You can join again later.')
    expect(screen.getByRole('button', { name: 'Close' })).toBeInTheDocument()

    await userEvent.keyboard('{Escape}')
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    })
    expect(trigger).toHaveFocus()
  })

  it('closes from a footer button', async () => {
    render(<Example />)
    await userEvent.click(screen.getByRole('button', { name: 'Leave team' }))
    await userEvent.click(screen.getByRole('button', { name: 'Stay in team' }))
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    })
  })

  it('keeps the theme of the ThemeScope it was opened from', async () => {
    render(
      <ThemeScope theme="light">
        <Example />
      </ThemeScope>,
    )
    await userEvent.click(screen.getByRole('button', { name: 'Leave team' }))
    expect(screen.getByRole('dialog')).toHaveClass('light', 'bg-surface-raised')
  })

  it('has no axe violations when open', async () => {
    render(<Example />)
    await userEvent.click(screen.getByRole('button', { name: 'Leave team' }))
    expect(await axe(document.body)).toHaveNoViolations()
  })
})
