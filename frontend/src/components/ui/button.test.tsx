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

  it('pairs every yellow hover with dark text (brand guide Δ)', () => {
    render(
      <>
        <Button variant="outline">Outline</Button>
        <Button variant="ghost">Ghost</Button>
      </>,
    )
    for (const name of ['Outline', 'Ghost']) {
      expect(screen.getByRole('button', { name })).toHaveClass(
        'hover:bg-accent',
        'hover:text-accent-foreground',
      )
    }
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
