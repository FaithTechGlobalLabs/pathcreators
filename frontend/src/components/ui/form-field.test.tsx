import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { axe } from '../../test/axe'
import { Checkbox } from './checkbox'
import { FormField } from './form-field'
import { Input } from './input'
import { Label } from './label'
import { Textarea } from './textarea'

describe('inputs', () => {
  it('Input and Textarea take typing and use the AA input border', async () => {
    render(
      <>
        <Input aria-label="Email" />
        <Textarea aria-label="Notes" />
      </>,
    )
    const email = screen.getByRole('textbox', { name: 'Email' })
    await userEvent.type(email, 'maya@example.com')
    expect(email).toHaveValue('maya@example.com')
    expect(email).toHaveClass('border-input', 'focus-visible:ring-ring', 'text-base', 'md:text-sm')
    expect(screen.getByRole('textbox', { name: 'Notes' })).toHaveAttribute('rows', '3')
  })

  it('Label points at its control', () => {
    render(
      <>
        <Label htmlFor="n">Name</Label>
        <Input id="n" />
      </>,
    )
    expect(screen.getByLabelText('Name')).toBeInTheDocument()
  })
})

describe('<FormField> (forms)', () => {
  it('labels the control and describes it with the help text', () => {
    render(
      <FormField label="Team name" description="Pick something your teammates will recognise.">
        <Input />
      </FormField>,
    )
    const input = screen.getByRole('textbox', { name: 'Team name' })
    expect(input).toHaveAccessibleDescription('Pick something your teammates will recognise.')
    expect(input).not.toHaveAttribute('aria-invalid')
  })

  it('marks the control invalid and reads out the error', () => {
    render(
      <FormField label="Team name" required description="Help." error="Add a team name.">
        <Input />
      </FormField>,
    )
    const input = screen.getByRole('textbox', { name: /Team name/ })
    expect(input).toHaveAttribute('aria-invalid', 'true')
    expect(input).toHaveAttribute('aria-required', 'true')
    expect(input).toHaveAccessibleDescription('Help. Add a team name.')
    expect(screen.getByText('(required)')).toBeInTheDocument()
  })

  it('announces an error when it appears, even with focus already in the field', () => {
    const field = (error?: string) => (
      <FormField label="Email address" error={error}>
        <Input />
      </FormField>
    )
    const { rerender } = render(field())
    const input = screen.getByRole('textbox', { name: 'Email address' })
    input.focus()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(input).not.toHaveAttribute('aria-describedby')

    rerender(field('Enter your email address, like maya@example.org.'))
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Enter your email address, like maya@example.org.',
    )
    expect(input).toHaveFocus()
    expect(input).toHaveAccessibleDescription('Enter your email address, like maya@example.org.')
  })

  it('keeps a child id, so the label still points at the control', () => {
    render(
      <FormField label="Team name" description="Help.">
        <Input id="team-name" />
      </FormField>,
    )
    const input = screen.getByRole('textbox', { name: 'Team name' })
    expect(input).toHaveAttribute('id', 'team-name')
    expect(input).toHaveAccessibleDescription('Help.')
  })

  it("merges the child's aria-describedby with the help text and error", () => {
    render(
      <>
        <p id="hint">Shown on your team page.</p>
        <FormField label="Team name" description="Help." error="Add a team name.">
          <Input aria-describedby="hint" />
        </FormField>
      </>,
    )
    expect(screen.getByRole('textbox', { name: 'Team name' })).toHaveAccessibleDescription(
      'Shown on your team page. Help. Add a team name.',
    )
  })

  it('puts a checkbox before its label in the inline layout', async () => {
    render(
      <FormField label="Send me a reminder" layout="inline">
        <Checkbox />
      </FormField>,
    )
    const box = screen.getByRole('checkbox', { name: 'Send me a reminder' })
    expect(box).not.toBeChecked()
    await userEvent.click(screen.getByText('Send me a reminder'))
    expect(box).toBeChecked()
  })

  it('has no axe violations, valid or invalid', async () => {
    const { container } = render(
      <form>
        <FormField label="Team name" description="Help.">
          <Input />
        </FormField>
        <FormField label="Idea" error="Tell us a little more.">
          <Textarea />
        </FormField>
        <FormField label="Reminder" layout="inline">
          <Checkbox />
        </FormField>
      </form>,
    )
    expect(await axe(container)).toHaveNoViolations()
  })
})
