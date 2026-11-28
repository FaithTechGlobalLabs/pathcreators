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
  it('status badges are fills; warning is never a text colour (A11)', () => {
    render(
      <>
        <Badge variant="success">Ready</Badge>
        <Badge variant="warning">Needs attention</Badge>
        <Badge variant="info">Setting up</Badge>
      </>,
    )
    expect(screen.getByText('Ready')).toHaveClass('bg-success', 'text-success-foreground')
    expect(screen.getByText('Needs attention')).toHaveClass('bg-warning', 'text-warning-foreground')
    expect(screen.getByText('Needs attention')).not.toHaveClass('text-warning')
    expect(screen.getByText('Setting up')).toHaveClass('bg-info')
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
  it('is a polite status by default and can be an alert', () => {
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
    expect(screen.getByRole('status')).toHaveClass('bg-success', 'text-success-foreground')
    expect(screen.getByRole('alert')).toHaveClass('bg-destructive', 'text-destructive-foreground')
  })

  it('warning is a fill with its own foreground', () => {
    render(<Alert variant="warning">30 minutes left</Alert>)
    expect(screen.getByRole('status')).toHaveClass('bg-warning', 'text-warning-foreground')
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
