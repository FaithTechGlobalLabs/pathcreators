import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'

import { axe } from '../../test/axe'
import { Button } from './button'
import { ConfirmButton } from './confirm-dialog'
import { ErrorSummary } from './error-summary'
import { FocusedLayout } from './focused-layout'
import { FormField } from './form-field'
import { Input } from './input'
import { OtpInput } from './otp-input'
import { PasswordInput } from './password-input'
import { SettingsSection } from './settings-section'
import { StickyActionBar, StickySaveBar } from './sticky-action-bar'

describe('<PasswordInput>', () => {
  it('has an eye toggle with aria-pressed that shows and hides the password', async () => {
    const user = userEvent.setup()
    render(
      <FormField label="Password" description="At least 12 characters.">
        <PasswordInput autoComplete="current-password" />
      </FormField>,
    )
    const field = screen.getByLabelText('Password')
    expect(field).toHaveAttribute('type', 'password')
    expect(field).toHaveAccessibleDescription('At least 12 characters.')
    const toggle = screen.getByRole('button', { name: 'Show password' })
    expect(toggle).toHaveAttribute('aria-pressed', 'false')
    expect(toggle).toHaveAttribute('aria-controls', field.id)
    await user.click(toggle)
    expect(toggle).toHaveAttribute('aria-pressed', 'true')
    expect(field).toHaveAttribute('type', 'text')
    // The toggle is the next Tab stop after the field.
    field.focus()
    await user.tab()
    expect(toggle).toHaveFocus()
    expect(await axe(document.body)).toHaveNoViolations()
  })

  it('measures length against the policy minimum and describes the field with it', async () => {
    const user = userEvent.setup()
    render(
      <FormField label="New password">
        <PasswordInput strength={{ min: 12 }} />
      </FormField>,
    )
    const field = screen.getByLabelText('New password')
    expect(field).toHaveAccessibleDescription('Use at least 12 characters.')
    await user.type(field, 'lamplight')
    expect(field).toHaveAccessibleDescription('Too short: 3 more characters.')
    await user.type(field, ' at')
    expect(field).toHaveAccessibleDescription('Long enough.')
    await user.type(field, ' the build night')
    expect(field).toHaveAccessibleDescription('Strong.')
  })

  it('keeps FormField errors on the field', () => {
    render(
      <FormField label="Password" error="Choose a password.">
        <PasswordInput />
      </FormField>,
    )
    const field = screen.getByLabelText('Password')
    expect(field).toHaveAttribute('aria-invalid', 'true')
    expect(field).toHaveAccessibleDescription('Choose a password.')
  })
})

function Otp({ onComplete = vi.fn() }) {
  const [value, setValue] = useState('')
  return (
    <>
      <OtpInput
        label="Code from the email"
        value={value}
        onChange={setValue}
        onComplete={onComplete}
      />
      <p data-testid="value">{value}</p>
    </>
  )
}

describe('<OtpInput>', () => {
  const boxes = () =>
    within(screen.getByRole('group', { name: 'Code from the email' })).getAllByRole('textbox')

  it('is one named group of six numeric boxes', async () => {
    render(<Otp />)
    expect(boxes()).toHaveLength(6)
    expect(boxes()[0]).toHaveAccessibleName('Digit 1 of 6')
    expect(boxes()[0]).toHaveAttribute('autocomplete', 'one-time-code')
    expect(boxes()[0]).toHaveAttribute('inputmode', 'numeric')
    expect(await axe(document.body)).toHaveNoViolations()
  })

  it('moves on as you type, back on Backspace, and completes', async () => {
    const user = userEvent.setup()
    const onComplete = vi.fn()
    render(<Otp onComplete={onComplete} />)
    await user.click(boxes()[0] as HTMLElement)
    await user.keyboard('12a3')
    expect(screen.getByTestId('value')).toHaveTextContent('123')
    expect(boxes()[3]).toHaveFocus()
    await user.keyboard('{Backspace}')
    expect(screen.getByTestId('value')).toHaveTextContent(/^12$/)
    expect(boxes()[2]).toHaveFocus()
    await user.keyboard('{ArrowLeft}{Home}')
    expect(boxes()[0]).toHaveFocus()
    await user.keyboard('{End}')
    expect(boxes()[2]).toHaveFocus()
    await user.keyboard('3456')
    expect(onComplete).toHaveBeenCalledWith('123456')
  })

  it('fills every box from a pasted code, wherever you paste it', () => {
    const onComplete = vi.fn()
    render(<Otp onComplete={onComplete} />)
    fireEvent.paste(boxes()[3] as HTMLElement, { clipboardData: { getData: () => ' 482 913 ' } })
    expect(screen.getByTestId('value')).toHaveTextContent('482913')
    expect(onComplete).toHaveBeenCalledWith('482913')
  })

  it('takes a whole code typed or autofilled into the first box', () => {
    render(<Otp />)
    fireEvent.change(boxes()[0] as HTMLElement, { target: { value: '654321' } })
    expect(screen.getByTestId('value')).toHaveTextContent('654321')
  })

  it('never leaves gaps: focusing a later empty box goes to the first empty one', async () => {
    const user = userEvent.setup()
    render(<Otp />)
    await user.click(boxes()[4] as HTMLElement)
    expect(boxes()[0]).toHaveFocus()
  })

  it('is one Tab stop, so Tab leaves it even while the boxes are empty', async () => {
    const user = userEvent.setup()
    render(
      <>
        <button type="button">Before</button>
        <Otp />
        <button type="button">After</button>
      </>,
    )
    await user.tab()
    await user.tab()
    expect(boxes()[0]).toHaveFocus()
    await user.tab()
    expect(screen.getByRole('button', { name: 'After' })).toHaveFocus()
    await user.tab({ shift: true })
    expect(boxes()[0]).toHaveFocus()
    // The Tab stop follows the typing: after two digits it is the third box.
    await user.keyboard('12')
    expect(boxes().map((box) => box.tabIndex)).toEqual([-1, -1, 0, -1, -1, -1])
    await user.tab({ shift: true })
    expect(screen.getByRole('button', { name: 'Before' })).toHaveFocus()
  })

  it('lets the boxes shrink below their natural width (no sideways scroll at 320px)', () => {
    render(<Otp />)
    for (const box of boxes()) expect(box).toHaveClass('w-0', 'min-w-0')
  })
})

describe('<ErrorSummary>', () => {
  it('takes focus, lists the problems and links each to its field', async () => {
    const user = userEvent.setup()
    render(
      <>
        <ErrorSummary errors={[{ fieldId: 'team-name', message: 'Add a team name' }]} />
        <FormField label="Team name" error="Add a team name">
          <Input id="team-name" />
        </FormField>
      </>,
    )
    const summary = screen.getByRole('group', { name: 'Fix these to continue' })
    await waitFor(() => {
      expect(summary).toHaveFocus()
    })
    await user.click(within(summary).getByRole('link', { name: 'Add a team name' }))
    expect(screen.getByRole('textbox', { name: 'Team name' })).toHaveFocus()
    expect(await axe(document.body)).toHaveNoViolations()
  })

  it('renders nothing without errors', () => {
    const { container } = render(<ErrorSummary errors={[]} />)
    expect(container).toBeEmptyDOMElement()
  })
})

describe('<StickyActionBar> and <StickySaveBar>', () => {
  it('keeps Back before the primary in the DOM (Tab order, F-05)', () => {
    render(
      <StickyActionBar message="2 answers missing">
        <Button variant="outline">Back</Button>
        <Button>Continue</Button>
      </StickyActionBar>,
    )
    const [back, next] = screen.getAllByRole('button')
    expect(back).toHaveTextContent('Back')
    expect(next).toHaveTextContent('Continue')
    expect(document.querySelector('[data-slot=sticky-action-bar]')).toHaveClass(
      'sticky',
      'bottom-0',
    )
  })

  it('appears only while dirty, discards, and stays focused while saving', async () => {
    const user = userEvent.setup()
    const onDiscard = vi.fn()
    const onSave = vi.fn()
    const { rerender } = render(
      <StickySaveBar dirty={false} onDiscard={onDiscard} onSave={onSave} />,
    )
    expect(screen.queryByRole('region', { name: 'Unsaved changes' })).toBeNull()
    rerender(<StickySaveBar dirty onDiscard={onDiscard} onSave={onSave} />)
    expect(screen.getByRole('region', { name: 'Unsaved changes' })).toHaveTextContent(
      'You have unsaved changes',
    )
    await user.click(screen.getByRole('button', { name: 'Discard' }))
    expect(onDiscard).toHaveBeenCalledOnce()
    const save = screen.getByRole('button', { name: 'Save changes' })
    save.focus()
    rerender(<StickySaveBar dirty saving onDiscard={onDiscard} onSave={onSave} />)
    expect(screen.getByRole('button', { name: 'Saving…' })).toHaveFocus()
    expect(screen.getByRole('button', { name: 'Saving…' })).toHaveAttribute('aria-disabled', 'true')
  })
})

describe('<SettingsSection> and <FocusedLayout>', () => {
  it('a settings section is a region named by its heading', async () => {
    render(
      <SettingsSection
        title="Event details"
        description="What teams see."
        footer={<Button>Save</Button>}
      >
        <FormField label="Event name">
          <Input />
        </FormField>
      </SettingsSection>,
    )
    const section = screen.getByRole('region', { name: 'Event details' })
    expect(within(section).getByRole('heading', { level: 2 })).toHaveClass('type-h3')
    expect(await axe(document.body)).toHaveNoViolations()
  })

  it('a focused layout is a narrow column with the task as h1', () => {
    render(
      <FocusedLayout
        title="Join Lamplight"
        description="Rana invited you."
        back={<a href="/">Back</a>}
      >
        <Button>Join team</Button>
      </FocusedLayout>,
    )
    expect(screen.getByRole('heading', { level: 1, name: 'Join Lamplight' })).toBeInTheDocument()
    expect(document.querySelector('[data-slot=focused-layout]')).toHaveClass('max-w-narrow')
  })
})

describe('<ConfirmButton> impact and type-to-confirm', () => {
  it('shows the impact and keeps confirm disabled until the name is typed', async () => {
    const user = userEvent.setup()
    const onConfirm = vi.fn(() => Promise.resolve())
    render(
      <ConfirmButton
        label="Delete"
        accessibleLabel="Delete event Beirut"
        title="Delete Beirut?"
        description="This can’t be undone."
        impact="12 teams lose access."
        confirmText="Beirut"
        destructive
        confirmLabel="Delete event"
        pendingLabel="Deleting…"
        onConfirm={onConfirm}
      />,
    )
    await user.click(screen.getByRole('button', { name: 'Delete event Beirut' }))
    const dialog = await screen.findByRole('dialog', { name: 'Delete Beirut?' })
    expect(
      within(dialog).getByText('12 teams lose access.').closest('[data-slot=alert]'),
    ).toHaveClass('bg-destructive-subtle')
    const confirm = within(dialog).getByRole('button', { name: 'Delete event' })
    expect(confirm).toBeDisabled()
    const field = within(dialog).getByRole('textbox', { name: 'Type Beirut to confirm' })
    await user.type(field, 'Beiru')
    expect(confirm).toBeDisabled()
    await user.type(field, 't')
    expect(confirm).toBeEnabled()
    await user.click(confirm)
    expect(onConfirm).toHaveBeenCalledOnce()
  })
})
