import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { FlagIcon } from 'lucide-react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axe } from '../../test/axe'
import { ThemeProvider } from '../../theme/ThemeProvider'
import { Avatar, AvatarGroup } from './avatar'
import { CodeBlock } from './code-block'
import { CopyButton, CopyField } from './copy-button'
import { Countdown } from './countdown'
import { ErrorState } from './error-state'
import { initials } from './initials'
import { Meter } from './meter'
import { Skeleton, SkeletonText } from './skeleton'
import { Stat } from './stat'
import { LiveStatus, StatusDot } from './status-dot'
import { Timeline } from './timeline'
import { Toaster } from './toaster'

afterEach(() => {
  vi.restoreAllMocks()
})

describe('<Avatar>', () => {
  it('makes initials from names and emails', () => {
    expect(initials('Rana Khoury')).toBe('RK')
    expect(initials('Maya El Haddad')).toBe('MH')
    expect(initials('sami')).toBe('SA')
    expect(initials('maya.haddad@example.org')).toBe('MH')
    expect(initials('  ')).toBe('?')
  })

  it('is decorative next to a name, and an image named after the person on its own', () => {
    render(
      <>
        <Avatar name="Rana Khoury" />
        <Avatar name="Maya Haddad" decorative={false} />
      </>,
    )
    const maya = screen.getByRole('img', { name: 'Maya Haddad' })
    expect(maya.querySelector('[data-initials]')).toHaveAttribute('data-initials', 'MH')
    expect(screen.getAllByRole('img')).toHaveLength(1)
    expect(
      document.querySelector('[data-initials=RK]')?.closest('[data-slot=avatar]'),
    ).toHaveAttribute('aria-hidden', 'true')
  })

  it('groups avatars with +N and says everyone once', async () => {
    render(
      <AvatarGroup
        max={2}
        people={[{ name: 'Rana Khoury' }, { name: 'Maya Haddad' }, { name: 'Elias Saba' }]}
      />,
    )
    const group = screen.getByRole('img', { name: 'Rana Khoury, Maya Haddad and 1 more' })
    expect(group).toHaveTextContent('+1')
    expect(group.querySelectorAll('[data-initials]')).toHaveLength(2)
    expect(await axe(document.body)).toHaveNoViolations()
  })
})

describe('<Skeleton>', () => {
  it('is hidden from screen readers and pulses', () => {
    const { container } = render(
      <>
        <Skeleton className="h-4" />
        <SkeletonText lines={3} />
      </>,
    )
    for (const el of container.querySelectorAll('[data-slot^=skeleton]')) {
      expect(el.closest('[aria-hidden=true]')).not.toBeNull()
    }
    expect(container.querySelector('[data-slot=skeleton]')).toHaveClass('animate-pulse')
  })
})

describe('<Stat>', () => {
  it('says the change in words, not only with colour and an arrow', async () => {
    render(
      <Stat
        label="AI spend"
        value="$184"
        delta={{ value: '12%', direction: 'up', tone: 'negative', label: 'vs last event' }}
        trend={[1, 2, 3]}
      />,
    )
    const delta = document.querySelector('[data-slot=stat-delta]')
    expect(delta).toHaveTextContent('up 12% vs last event')
    expect(delta).toHaveClass('text-destructive-subtle-foreground')
    expect(document.querySelector('[data-slot=stat] svg[aria-hidden=true]')).not.toBeNull()
    expect(await axe(document.body)).toHaveNoViolations()
  })
})

describe('<Meter>', () => {
  it('is a labelled meter with its value in words, coloured by thresholds', async () => {
    render(
      <>
        <Meter label="AI budget" value={10} max={50} valueText="$10 of $50 used" />
        <Meter label="Tokens" value={45} max={50} valueText="45 of 50" />
        <Meter label="Requests" value={60} max={50} valueText="60 of 50" />
      </>,
    )
    const budget = screen.getByRole('meter', { name: 'AI budget' })
    expect(budget).toHaveAttribute('aria-valuenow', '10')
    expect(budget).toHaveAttribute('aria-valuetext', '$10 of $50 used')
    expect(screen.getByRole('meter', { name: 'Tokens' })).toHaveAttribute(
      'aria-valuetext',
      '45 of 50. Getting close',
    )
    const requests = screen.getByRole('meter', { name: 'Requests' })
    expect(requests).toHaveAttribute('aria-valuenow', '50')
    expect(requests.closest('[data-slot=meter]')).toHaveAttribute('data-tone', 'danger')
    expect(screen.getByText(/Limit reached/)).toBeInTheDocument()
    expect(await axe(document.body)).toHaveNoViolations()
  })
})

describe('<StatusDot> and <LiveStatus>', () => {
  it('the dot is decorative; the pill says the status and can announce changes', () => {
    const { rerender } = render(
      <>
        <StatusDot status="running" />
        <LiveStatus status="running" live>
          Creating repository
        </LiveStatus>
      </>,
    )
    expect(document.querySelector('[data-slot=status-dot]')).toHaveAttribute('aria-hidden', 'true')
    expect(screen.getByRole('status')).toHaveTextContent('Creating repository')
    // The pulse only moves when motion is allowed.
    expect(document.querySelector('.motion-safe\\:animate-ping')).not.toBeNull()
    rerender(<LiveStatus status="success">Ready</LiveStatus>)
    expect(screen.queryByRole('status')).toBeNull()
    expect(screen.getByText('Ready').closest('[data-status]')).toHaveAttribute(
      'data-status',
      'success',
    )
  })
})

describe('<Countdown>', () => {
  const now = new Date('2026-12-02T19:00:00Z')

  it('shows the time left, with a spoken long form and the end time', () => {
    render(<Countdown to={new Date('2026-12-02T21:50:00Z')} now={now} />)
    const time = document.querySelector('time')
    expect(time).toHaveAttribute('dateTime', '2026-12-02T21:50:00.000Z')
    expect(time).toHaveTextContent('2 h 50 m left')
    expect(time).toHaveTextContent('2 hours 50 minutes left')
    expect(time).not.toHaveAttribute('aria-live')
  })

  it('spells the units out for big type, once (#15)', () => {
    render(<Countdown long to={new Date('2026-12-03T20:00:00Z')} now={now} />)
    const time = document.querySelector('time')
    expect(time?.textContent).toBe('1 day 1 hour left')
  })

  it('turns amber near the end and says when time is up', () => {
    const { rerender } = render(
      <Countdown to={new Date('2026-12-02T19:20:00Z')} now={now} warnBelowMinutes={30} />,
    )
    expect(document.querySelector('time')).toHaveClass('text-warning-subtle-foreground')
    rerender(<Countdown to={new Date('2026-12-02T18:00:00Z')} now={now} />)
    expect(document.querySelector('time')).toHaveTextContent('Time is up')
  })

  it('refreshes once a minute', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-12-02T19:00:00Z'))
    render(<Countdown to={new Date('2026-12-02T19:05:00Z')} />)
    expect(document.querySelector('time')).toHaveTextContent('5 m left')
    act(() => {
      vi.advanceTimersByTime(60_000)
    })
    expect(document.querySelector('time')).toHaveTextContent('4 m left')
    vi.useRealTimers()
  })
})

describe('<Timeline>', () => {
  it('is a named ordered list of events with their times', async () => {
    render(
      <Timeline
        label="Audit log"
        items={[
          {
            id: '1',
            title: 'Rana approved Lamplight',
            time: { dateTime: '2026-12-02T18:04:00Z', label: '6:04 pm' },
            icon: <FlagIcon />,
            tone: 'success',
          },
          {
            id: '2',
            title: 'Budget raised',
            time: { dateTime: '2026-12-02T17:40:00Z', label: '5:40 pm' },
          },
        ]}
      />,
    )
    const list = screen.getByRole('list', { name: 'Audit log' })
    expect(list.tagName).toBe('OL')
    const items = within(list).getAllByRole('listitem')
    expect(items).toHaveLength(2)
    expect(within(items[0] as HTMLElement).getByText('6:04 pm')).toHaveAttribute(
      'dateTime',
      '2026-12-02T18:04:00Z',
    )
    expect(await axe(document.body)).toHaveNoViolations()
  })
})

describe('<ErrorState>', () => {
  it('has a code, a titled heading, the reason and actions', () => {
    render(
      <ErrorState
        code="404"
        title="We can’t find that page"
        reason="Check the address."
        primaryAction={<button type="button">Go to your team</button>}
      />,
    )
    expect(
      screen.getByRole('heading', { level: 1, name: 'We can’t find that page' }),
    ).toBeInTheDocument()
    expect(screen.getByText('404')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Go to your team' })).toBeInTheDocument()
  })
})

describe('<CopyButton>, <CopyField> and <CodeBlock>', () => {
  function withToaster(ui: React.ReactNode) {
    return render(
      <ThemeProvider defaultTheme="dark">
        {ui}
        <Toaster />
      </ThemeProvider>,
    )
  }

  it('copies the value and confirms with a toast and a check mark', async () => {
    // userEvent.setup() installs its own clipboard, so spy on it afterwards.
    const user = userEvent.setup()
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue()
    withToaster(
      <CopyButton
        value="https://pc.example/join/x"
        label="Copy invite link"
        copiedMessage="Invite link copied"
      />,
    )
    const button = screen.getByRole('button', { name: 'Copy invite link' })
    await user.click(button)
    expect(writeText).toHaveBeenCalledWith('https://pc.example/join/x')
    expect(await screen.findByText('Invite link copied')).toBeInTheDocument()
    expect(button).toHaveAttribute('data-copied', 'true')
  })

  it('says to copy by hand when the clipboard is blocked', async () => {
    const user = userEvent.setup()
    vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(new Error('denied'))
    withToaster(<CopyButton value="x" />)
    await user.click(screen.getByRole('button', { name: 'Copy' }))
    expect(await screen.findByText(/copy it yourself/)).toBeInTheDocument()
  })

  it('CopyField is a named read-only field with its copy button', async () => {
    render(<CopyField label="Invite link" value="https://pc.example/join/x" />)
    const field = screen.getByRole('textbox', { name: 'Invite link' })
    expect(field).toHaveAttribute('readonly')
    expect(field).toHaveValue('https://pc.example/join/x')
    expect(screen.getByRole('button', { name: 'Copy invite link' })).toBeInTheDocument()
    expect(await axe(document.body)).toHaveNoViolations()
  })

  it('CodeBlock is a named, focusable scrolling region in monospace with a copy button', async () => {
    render(<CodeBlock label="Install command" code={'npm i -g creator\ncreator login'} prompt />)
    const region = screen.getByRole('region', { name: 'Install command' })
    expect(region).toHaveAttribute('tabindex', '0')
    expect(region).toHaveClass('font-mono')
    expect(region).toHaveTextContent('npm i -g creator')
    expect(screen.getByRole('button', { name: 'Copy code' })).toBeInTheDocument()
    expect(await axe(document.body)).toHaveNoViolations()
  })
})
