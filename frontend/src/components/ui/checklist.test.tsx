import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'

import { axe } from '../../test/axe'
import { Checkbox } from './checkbox'
import { Checklist, type ChecklistItem } from './checklist'

const steps: ChecklistItem[] = [
  { id: 'team', label: 'Form your team', done: true },
  {
    id: 'invite',
    label: 'Accept the GitHub invite',
    description: 'Check your email.',
    done: false,
  },
]

function Interactive({ onChange }: { onChange?: (id: string, done: boolean) => void }) {
  const [items, setItems] = useState(steps)
  return (
    <Checklist
      label="Get your team ready"
      items={items}
      onCheckedChange={(id, done) => {
        onChange?.(id, done)
        setItems((all) => all.map((i) => (i.id === id ? { ...i, done } : i)))
      }}
    />
  )
}

describe('<Checkbox>', () => {
  it('toggles with a click and with Space', async () => {
    render(<Checkbox aria-label="Agree" />)
    const box = screen.getByRole('checkbox', { name: 'Agree' })
    await userEvent.click(box)
    expect(box).toBeChecked()
    box.focus()
    await userEvent.keyboard(' ')
    expect(box).not.toBeChecked()
  })
})

describe('<Checklist>', () => {
  it('interactive: a named group of checkboxes with a live count', async () => {
    const onChange = vi.fn()
    render(<Interactive onChange={onChange} />)
    const group = screen.getByRole('group', { name: 'Get your team ready' })
    expect(group).toHaveAccessibleDescription('1 of 2 done')
    const invite = within(group).getByRole('checkbox', { name: 'Accept the GitHub invite' })
    expect(invite).toHaveAccessibleDescription('Check your email.')
    expect(within(group).getByRole('checkbox', { name: 'Form your team' })).toBeChecked()

    await userEvent.click(invite)
    expect(onChange).toHaveBeenCalledWith('invite', true)
    expect(invite).toBeChecked()
    expect(screen.getByText('2 of 2 done')).toBeInTheDocument()
  })

  it('read only: states each item in words, not only with an icon', () => {
    render(<Checklist label="Team Lamplight" items={steps} />)
    const list = screen.getByRole('list', { name: 'Team Lamplight' })
    const items = within(list).getAllByRole('listitem')
    expect(items[0]).toHaveTextContent('Done: Form your team')
    expect(items[1]).toHaveTextContent('To do: Accept the GitHub invite')
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
    expect(screen.getByText('1 of 2 done')).toBeInTheDocument()
  })

  it('has no axe violations in either mode', async () => {
    const { container } = render(
      <div>
        <Interactive />
        <Checklist label="Read only" items={steps} />
      </div>,
    )
    expect(await axe(container)).toHaveNoViolations()
  })
})
