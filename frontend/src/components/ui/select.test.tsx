import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { axe } from '../../test/axe'
import { FormField } from './form-field'
import { Input } from './input'
import { Select } from './select'

describe('<Select> and <Input>', () => {
  it('a select inside FormField gets its label and error, and changes by keyboard', async () => {
    render(
      <FormField label="Time zone" error="Pick the event's time zone.">
        <Select defaultValue="">
          <option value="" disabled>
            Choose…
          </option>
          <option value="Asia/Beirut">Beirut</option>
          <option value="Europe/London">London</option>
        </Select>
      </FormField>,
    )
    const select = screen.getByRole('combobox', { name: 'Time zone' })
    expect(select).toHaveAttribute('aria-invalid', 'true')
    expect(select).toHaveAccessibleDescription("Pick the event's time zone.")
    await userEvent.selectOptions(select, 'Europe/London')
    expect(select).toHaveValue('Europe/London')
  })

  it('inputs and selects share heights: 44px on phones, 40px from md', () => {
    render(
      <>
        <Input aria-label="Name" />
        <Select aria-label="Role">
          <option>Builder</option>
        </Select>
      </>,
    )
    for (const control of [
      screen.getByRole('textbox', { name: 'Name' }),
      screen.getByRole('combobox', { name: 'Role' }),
    ]) {
      expect(control).toHaveClass('h-11', 'md:h-10', 'aria-invalid:border-destructive')
      expect(control.className).not.toMatch(/(^| )disabled:opacity/)
    }
  })

  it('has no axe violations', async () => {
    const { container } = render(
      <Select aria-label="Role">
        <option>Builder</option>
      </Select>,
    )
    expect(await axe(container)).toHaveNoViolations()
  })
})
