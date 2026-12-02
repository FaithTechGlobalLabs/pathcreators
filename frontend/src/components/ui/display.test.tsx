import { render, screen, within } from '@testing-library/react'
import { InboxIcon } from 'lucide-react'
import { describe, expect, it } from 'vitest'

import { axe } from '../../test/axe'
import { Alert, AlertDescription, AlertTitle } from './alert'
import { Badge } from './badge'
import { Button } from './button'
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from './card'
import { EmptyState } from './empty-state'
import { Progress } from './progress'
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from './table'

describe('<Card>', () => {
  it('renders a titled card, with the heading level the page needs', () => {
    render(
      <Card>
        <CardHeader>
          <CardTitle as="h3">Your team page</CardTitle>
          <CardDescription>Everything in one place.</CardDescription>
        </CardHeader>
        <CardContent>Body</CardContent>
        <CardFooter>Footer</CardFooter>
      </Card>,
    )
    expect(screen.getByRole('heading', { level: 3, name: 'Your team page' })).toBeInTheDocument()
    expect(screen.getByText('Body').parentElement).toHaveClass('bg-card', 'text-card-foreground')
  })

  it('feature variant is the yellow block with dark text, description included', () => {
    render(
      <Card variant="feature">
        <CardDescription>2 h 50 m left</CardDescription>
      </Card>,
    )
    const card = screen.getByText('2 h 50 m left').parentElement
    expect(card).toHaveClass('bg-accent', 'text-accent-foreground')
    expect(screen.getByText('2 h 50 m left')).toHaveClass(
      'in-data-[variant=feature]:text-accent-foreground',
    )
  })
})

describe('<Badge>', () => {
  it('status badges are subtle by default; warning is never plain text-warning (A11)', () => {
    render(
      <>
        <Badge variant="success">Ready</Badge>
        <Badge variant="warning">Needs attention</Badge>
        <Badge variant="info">Setting up</Badge>
        <Badge variant="danger">Blocked</Badge>
      </>,
    )
    expect(screen.getByText('Ready')).toHaveClass(
      'bg-success-subtle',
      'text-success-subtle-foreground',
      'border-success-border',
      'rounded-full',
    )
    expect(screen.getByText('Needs attention')).toHaveClass('bg-warning-subtle')
    expect(screen.getByText('Needs attention')).not.toHaveClass('text-warning')
    expect(screen.getByText('Setting up')).toHaveClass('bg-info-subtle')
    expect(screen.getByText('Blocked')).toHaveClass('bg-destructive-subtle')
  })

  it('solid appearance is the fill with its foreground; tags are square', () => {
    render(
      <>
        <Badge variant="warning" appearance="solid">
          Late
        </Badge>
        <Badge variant="outline" shape="tag">
          v2
        </Badge>
      </>,
    )
    expect(screen.getByText('Late')).toHaveClass('bg-warning', 'text-warning-foreground')
    expect(screen.getByText('v2')).toHaveClass('rounded-sm')
  })

  it('can lead with a decorative status dot', () => {
    render(
      <Badge variant="success" dot>
        Live
      </Badge>,
    )
    const badge = screen.getByText('Live')
    const dot = badge.querySelector('[data-slot=badge-dot]')
    expect(dot).toHaveAttribute('aria-hidden', 'true')
    expect(badge).toHaveTextContent(/^Live$/)
  })
})

describe('<Progress>', () => {
  it('exposes a named progressbar with its value', () => {
    render(<Progress value={75} aria-label="Team setup" />)
    const bar = screen.getByRole('progressbar', { name: 'Team setup' })
    expect(bar).toHaveAttribute('aria-valuenow', '75')
    expect(bar).toHaveAttribute('aria-valuemax', '100')
    expect(bar).toHaveAttribute('aria-valuetext', '75%')
    expect(bar).toHaveClass('rounded-none')
  })

  it('clamps the value to 0..max, so screen readers still get a number', () => {
    const { container } = render(
      <>
        <Progress value={30} max={20} aria-label="Over" />
        <Progress value={-5} aria-label="Under" />
      </>,
    )
    const over = screen.getByRole('progressbar', { name: 'Over' })
    expect(over).toHaveAttribute('aria-valuenow', '20')
    expect(over).toHaveAttribute('aria-valuetext', '100%')
    expect(screen.getByRole('progressbar', { name: 'Under' })).toHaveAttribute('aria-valuenow', '0')
    const indicator = container.querySelector('[data-slot=progress-indicator]')
    expect(indicator).toHaveStyle({ transform: 'translateX(-0%)' })
  })
})

describe('<Table>', () => {
  it('renders column headers with scope and a caption', () => {
    render(
      <Table>
        <TableCaption>Teams</TableCaption>
        <TableHeader>
          <TableRow>
            <TableHead>Team</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          <TableRow>
            <TableCell>Lamplight</TableCell>
          </TableRow>
        </TableBody>
      </Table>,
    )
    const table = screen.getByRole('table', { name: 'Teams' })
    expect(within(table).getByRole('columnheader', { name: 'Team' })).toHaveAttribute(
      'scope',
      'col',
    )
    expect(within(table).getByRole('cell', { name: 'Lamplight' })).toBeInTheDocument()
  })
})

describe('<Alert>', () => {
  it('is a polite status by default and can be an alert; tinted, not a solid slab', () => {
    render(
      <>
        <Alert variant="success">
          <AlertTitle>Repository created</AlertTitle>
          <AlertDescription>Everyone has been invited.</AlertDescription>
        </Alert>
        <Alert variant="destructive" role="alert">
          <AlertTitle>We couldn’t reach PathCreators</AlertTitle>
        </Alert>
      </>,
    )
    expect(screen.getByRole('status')).toHaveClass(
      'bg-success-subtle',
      'border-success-border',
      'text-foreground',
    )
    expect(screen.getByRole('status')).not.toHaveClass('bg-success')
    expect(screen.getByRole('alert')).toHaveClass('bg-destructive-subtle')
  })

  it('shows the variant icon, a title and an action when asked', () => {
    render(
      <Alert variant="warning" icon title="30 minutes left" action={<Button>Push now</Button>}>
        <AlertDescription>Commit and push your work.</AlertDescription>
      </Alert>,
    )
    const alert = screen.getByRole('status')
    expect(alert).toHaveClass('bg-warning-subtle', '[&>svg]:text-warning-subtle-foreground')
    expect(alert.querySelector(':scope > svg')).toHaveAttribute('aria-hidden', 'true')
    expect(within(alert).getByText('30 minutes left')).toHaveClass('font-semibold')
    expect(within(alert).getByRole('button', { name: 'Push now' })).toBeInTheDocument()
  })

  it('danger is an alias of destructive', () => {
    render(<Alert variant="danger">Broken</Alert>)
    expect(screen.getByRole('status')).toHaveClass('bg-destructive-subtle')
  })
})

describe('<Card> elevation', () => {
  it('is flat (e0) by default and raised (e1) on request', () => {
    render(
      <>
        <Card>Flat</Card>
        <Card elevation="raised">Raised</Card>
      </>,
    )
    expect(screen.getByText('Flat')).not.toHaveClass('shadow-sm')
    expect(screen.getByText('Flat')).toHaveAttribute('data-elevation', 'flat')
    expect(screen.getByText('Raised')).toHaveClass('bg-surface-raised', 'shadow-e1')
  })
})

describe('<Progress> tone', () => {
  it('colours the bar by tone and has a small size', () => {
    const { container } = render(
      <Progress value={100} tone="success" size="sm" aria-label="Done" />,
    )
    expect(screen.getByRole('progressbar', { name: 'Done' })).toHaveClass('h-1.5')
    expect(container.querySelector('[data-slot=progress-indicator]')).toHaveClass('bg-success')
  })
})

describe('<EmptyState>', () => {
  it('says why it is empty and offers one next step', () => {
    render(
      <EmptyState
        icon={<InboxIcon />}
        title="No teams yet"
        description="Share the sign-up link to get started."
        action={<Button>Copy sign-up link</Button>}
        headingLevel={2}
      />,
    )
    expect(screen.getByRole('heading', { level: 2, name: 'No teams yet' })).toBeInTheDocument()
    expect(screen.getByText('Share the sign-up link to get started.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Copy sign-up link' })).toBeInTheDocument()
  })
})

describe('display components', () => {
  it('have no axe violations', async () => {
    const { container } = render(
      <div>
        <Card>
          <CardHeader>
            <CardTitle>Card</CardTitle>
          </CardHeader>
        </Card>
        {(
          ['default', 'secondary', 'outline', 'success', 'warning', 'info', 'destructive'] as const
        ).map((v) => (
          <Badge key={v} variant={v}>
            {v}
          </Badge>
        ))}
        <Progress value={40} aria-label="Setup" />
        <Table>
          <TableCaption>Teams</TableCaption>
          <TableHeader>
            <TableRow>
              <TableHead>Team</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            <TableRow>
              <TableCell>Lamplight</TableCell>
            </TableRow>
          </TableBody>
        </Table>
        {(['default', 'info', 'success', 'warning', 'destructive'] as const).map((v) => (
          <Alert key={v} variant={v}>
            <InboxIcon aria-hidden="true" />
            <AlertTitle>{v}</AlertTitle>
          </Alert>
        ))}
        <EmptyState icon={<InboxIcon />} title="Nothing yet" headingLevel={2} />
      </div>,
    )
    expect(await axe(container)).toHaveNoViolations()
  })
})
