import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { axe } from '../../test/axe'
import { ConfirmButton } from './confirm-dialog'

function setup(onConfirm: () => Promise<unknown>, onClose = vi.fn()) {
  render(
    <ConfirmButton
      label="Disable"
      accessibleLabel="Disable key-1"
      title="Disable key-1?"
      description="Requests go elsewhere."
      confirmLabel="Disable now"
      pendingLabel="Disabling…"
      onConfirm={onConfirm}
      onClose={onClose}
    />,
  )
  return { onClose, user: userEvent.setup() }
}

describe('ConfirmButton', () => {
  it('asks first, then runs the change and closes', async () => {
    const onConfirm = vi.fn(() => Promise.resolve())
    const { user, onClose } = setup(onConfirm)
    await user.click(screen.getByRole('button', { name: 'Disable key-1' }))
    const dialog = await screen.findByRole('dialog', { name: 'Disable key-1?' })
    expect(onConfirm).not.toHaveBeenCalled()
    expect(await axe(dialog)).toHaveNoViolations()
    await user.click(screen.getByRole('button', { name: 'Disable now' }))
    expect(onConfirm).toHaveBeenCalledOnce()
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(onClose).toHaveBeenCalledOnce()
  })

  it('stays open with the problem when the change fails', async () => {
    const failure = Object.assign(new Error('That upstream is in use.'), { code: 'in_use' })
    const { user } = setup(() => Promise.reject(failure))
    await user.click(screen.getByRole('button', { name: 'Disable key-1' }))
    await user.click(await screen.findByRole('button', { name: 'Disable now' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('That upstream is in use.')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })

  it('calls onClose when cancelled, so secrets can be cleared', async () => {
    const { user, onClose } = setup(() => Promise.resolve())
    await user.click(screen.getByRole('button', { name: 'Disable key-1' }))
    await user.click(await screen.findByRole('button', { name: 'Cancel' }))
    expect(onClose).toHaveBeenCalledOnce()
  })
})
