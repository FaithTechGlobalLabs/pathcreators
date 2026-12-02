import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { axe } from '../../test/axe'
import { Button } from './button'

describe('<Button>', () => {
  it('is a real button (type="button" unless set) that reacts to clicks', async () => {
    const onClick = vi.fn()
    render(<Button onClick={onClick}>Create repository</Button>)
    const button = screen.getByRole('button', { name: 'Create repository' })
    expect(button).toHaveAttribute('type', 'button')
    await userEvent.click(button)
    expect(onClick).toHaveBeenCalledOnce()
  })

  it('uses the accent fill by default, as Pathfinder does', () => {
    render(<Button>Go</Button>)
    expect(screen.getByRole('button')).toHaveClass('bg-accent', 'text-accent-foreground')
  })

  it('quiet variants hover to the neutral fill, never to yellow (audit S-02)', () => {
    render(
      <>
        <Button variant="outline">Outline</Button>
        <Button variant="ghost">Ghost</Button>
        <Button variant="secondary">Secondary</Button>
      </>,
    )
    for (const name of ['Outline', 'Ghost', 'Secondary']) {
      const button = screen.getByRole('button', { name })
      expect(button.className).not.toMatch(/hover:bg-accent/)
    }
    expect(screen.getByRole('button', { name: 'Outline' })).toHaveClass('hover:bg-hover')
    expect(screen.getByRole('button', { name: 'Ghost' })).toHaveClass('hover:bg-hover')
  })

  it('primary is an alias of the default yellow button', () => {
    render(<Button variant="primary">Go</Button>)
    expect(screen.getByRole('button')).toHaveClass('bg-accent', 'text-accent-foreground')
  })

  it('disabled is a muted fill, not a half-transparent yellow (audit S-03)', () => {
    render(<Button disabled>Approve</Button>)
    const button = screen.getByRole('button')
    expect(button).toHaveClass('disabled:bg-muted', 'disabled:text-muted-foreground')
    expect(button.className).not.toMatch(/(^| )disabled:opacity/)
  })

  it('shows a spinner while busy, without changing the name', () => {
    const { rerender } = render(<Button>Save</Button>)
    expect(screen.getByRole('button').querySelector('svg')).toBeNull()
    rerender(<Button busy>Saving…</Button>)
    const button = screen.getByRole('button', { name: 'Saving…' })
    expect(button).toHaveAttribute('data-busy', 'true')
    expect(button.querySelector('svg')).toHaveAttribute('aria-hidden', 'true')
  })

  it('link variant uses the AA-safe link colour and every variant has the focus ring', () => {
    render(<Button variant="link">Read the guide</Button>)
    const button = screen.getByRole('button')
    expect(button).toHaveClass('text-link', 'focus-visible:ring-2', 'focus-visible:ring-ring')
    expect(button).not.toHaveClass('text-primary')
  })

  it('renders a link with button styles through asChild', () => {
    render(
      <Button asChild variant="secondary">
        <a href="/teams">Open team page</a>
      </Button>,
    )
    const link = screen.getByRole('link', { name: 'Open team page' })
    expect(link).toHaveClass('bg-secondary')
    expect(link).not.toHaveAttribute('type')
  })

  it('does not fire when disabled', async () => {
    const onClick = vi.fn()
    render(
      <Button disabled onClick={onClick}>
        Save
      </Button>,
    )
    await userEvent.click(screen.getByRole('button'))
    expect(onClick).not.toHaveBeenCalled()
  })

  it('while busy, ignores presses and keeps focus (a disabled button would drop it)', async () => {
    const user = userEvent.setup()
    const onClick = vi.fn()
    const onSubmit = vi.fn((e: { preventDefault: () => void }) => {
      e.preventDefault()
    })
    const view = (busy: boolean) => (
      <form onSubmit={onSubmit}>
        <input aria-label="Name" />
        <Button type="submit" busy={busy} onClick={onClick}>
          {busy ? 'Saving…' : 'Save'}
        </Button>
      </form>
    )
    const { rerender } = render(view(false))
    const button = screen.getByRole('button', { name: 'Save' })
    button.focus()
    rerender(view(true))
    expect(button).toHaveFocus()
    expect(button).toHaveAttribute('aria-disabled', 'true')
    expect(button).toBeEnabled()
    await user.keyboard('{Enter}')
    await user.type(screen.getByRole('textbox', { name: 'Name' }), 'Maya{Enter}')
    expect(onClick).not.toHaveBeenCalled()
    expect(onSubmit).not.toHaveBeenCalled()

    rerender(view(false))
    await user.keyboard('{Enter}')
    expect(onSubmit).toHaveBeenCalledOnce()
    expect(onClick).toHaveBeenCalledOnce()
  })

  it('keeps black text readable on the red button when hovered in the dark theme', () => {
    render(<Button variant="destructive">Remove</Button>)
    expect(screen.getByRole('button')).toHaveClass(
      'dark:hover:bg-destructive',
      'dark:hover:brightness-110',
    )
  })

  it('has no axe violations, including an icon-only button with a label', async () => {
    const { container } = render(
      <div>
        {(['default', 'secondary', 'outline', 'ghost', 'destructive', 'link'] as const).map((v) => (
          <Button key={v} variant={v}>
            {v}
          </Button>
        ))}
        <Button size="icon" aria-label="Add teammate">
          +
        </Button>
      </div>,
    )
    expect(await axe(container)).toHaveNoViolations()
  })
})
