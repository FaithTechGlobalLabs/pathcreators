import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axe } from '../../test/axe'
import { DataTable, type DataTableColumn } from './data-table'
import { FilterChips } from './filter-chips'

interface Team {
  id: string
  name: string
  members: number
  status: string
}

const teams: Team[] = [
  { id: 'a', name: 'Lamplight', members: 4, status: 'Ready' },
  { id: 'b', name: 'Mustard Seed', members: 12, status: 'Blocked' },
  { id: 'c', name: 'Open Table', members: 3, status: 'Ready' },
]

const columns: DataTableColumn<Team>[] = [
  { id: 'name', header: 'Team', rowHeader: true, cell: (t) => t.name, sortValue: (t) => t.name },
  {
    id: 'members',
    header: 'Members',
    numeric: true,
    cell: (t) => t.members,
    sortValue: (t) => t.members,
  },
  { id: 'status', header: 'Status', cell: (t) => t.status },
]

function Table(props: Partial<Parameters<typeof DataTable<Team>>[0]>) {
  const [selected, setSelected] = useState<string[]>([])
  return (
    <DataTable
      label="Teams"
      data={teams}
      columns={columns}
      getRowId={(t) => t.id}
      getRowLabel={(t) => t.name}
      selectedIds={selected}
      onSelectedIdsChange={setSelected}
      {...props}
    />
  )
}

const rowNames = () =>
  within(screen.getByRole('table', { name: 'Teams' }))
    .getAllByRole('rowheader')
    .map((cell) => cell.textContent)

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('<DataTable>', () => {
  it('is a captioned table with row headers and right-aligned numbers', async () => {
    render(<Table />)
    const table = screen.getByRole('table', { name: 'Teams' })
    expect(
      within(table)
        .getAllByRole('columnheader')
        .map((h) => h.textContent),
    ).toEqual(['Team', 'Members', 'Status'])
    expect(rowNames()).toEqual(['Lamplight', 'Mustard Seed', 'Open Table'])
    expect(within(table).getByRole('cell', { name: '12' })).toHaveClass(
      'text-right',
      'tabular-nums',
    )
    expect(await axe(document.body)).toHaveNoViolations()
  })

  it('sorts by a header button and says the order with aria-sort', async () => {
    const user = userEvent.setup()
    render(<Table />)
    const members = screen.getByRole('columnheader', { name: /Members/ })
    expect(members).not.toHaveAttribute('aria-sort')
    await user.click(within(members).getByRole('button', { name: 'Members' }))
    expect(members).toHaveAttribute('aria-sort', 'ascending')
    expect(rowNames()).toEqual(['Open Table', 'Lamplight', 'Mustard Seed'])
    await user.click(within(members).getByRole('button', { name: 'Members' }))
    expect(members).toHaveAttribute('aria-sort', 'descending')
    expect(rowNames()).toEqual(['Mustard Seed', 'Lamplight', 'Open Table'])
    // Unsortable columns are plain headers.
    expect(
      within(screen.getByRole('columnheader', { name: 'Status' })).queryByRole('button'),
    ).toBeNull()
  })

  it('has a named row-actions menu per row', async () => {
    const user = userEvent.setup()
    const remove = vi.fn()
    render(
      <Table
        rowActions={() => [
          { label: 'Open', onSelect: vi.fn() },
          { label: 'Remove team', onSelect: remove, destructive: true },
        ]}
      />,
    )
    await user.click(screen.getByRole('button', { name: 'Actions for Mustard Seed' }))
    await user.click(await screen.findByRole('menuitem', { name: 'Remove team' }))
    expect(remove).toHaveBeenCalledWith(teams[1])
  })

  it('selects rows and the whole page, with a count', async () => {
    const user = userEvent.setup()
    render(<Table selectable />)
    await user.click(screen.getByRole('checkbox', { name: 'Select Lamplight' }))
    const all = screen.getByRole('checkbox', { name: 'Select all rows on this page' })
    expect(all).toHaveAttribute('aria-checked', 'mixed')
    expect(screen.getByRole('status')).toHaveTextContent('1 selected')
    await user.click(all)
    expect(screen.getByRole('status')).toHaveTextContent('3 selected')
    await user.click(all)
    expect(screen.queryByRole('status')).toBeNull()
  })

  it('opens a row from its title button or a click on the row', async () => {
    const user = userEvent.setup()
    const onRowClick = vi.fn()
    render(<Table onRowClick={onRowClick} activeRowId="c" />)
    await user.click(screen.getByRole('button', { name: 'Lamplight' }))
    expect(onRowClick).toHaveBeenLastCalledWith(teams[0])
    await user.click(screen.getByRole('cell', { name: '12' }))
    expect(onRowClick).toHaveBeenLastCalledWith(teams[1])
    expect(screen.getByRole('button', { name: 'Open Table' }).closest('tr')).toHaveAttribute(
      'data-state',
      'selected',
    )
  })

  it('shows the empty state instead of rows', () => {
    render(<Table data={[]} empty={<p>No teams yet.</p>} />)
    expect(screen.getByText('No teams yet.')).toBeInTheDocument()
    expect(within(screen.getByRole('table')).queryAllByRole('rowheader')).toHaveLength(0)
  })

  it('pages through rows', async () => {
    const user = userEvent.setup()
    render(<Table pageSize={2} />)
    expect(rowNames()).toEqual(['Lamplight', 'Mustard Seed'])
    expect(screen.getByText('1–2 of 3')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Previous page' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Next page' }))
    expect(rowNames()).toEqual(['Open Table'])
    expect(screen.getByRole('button', { name: 'Next page' })).toBeDisabled()
  })

  it('hides columns and changes density from the View menu', async () => {
    const user = userEvent.setup()
    render(<Table viewOptions />)
    await user.click(screen.getByRole('button', { name: 'View' }))
    await user.click(await screen.findByRole('menuitemcheckbox', { name: 'Status' }))
    await user.click(screen.getByRole('menuitemradio', { name: 'Compact' }))
    await user.keyboard('{Escape}')
    await waitFor(() => {
      expect(screen.queryByRole('menu')).toBeNull()
    })
    expect(screen.queryByRole('columnheader', { name: 'Status' })).toBeNull()
    expect(screen.getByRole('cell', { name: '12' })).toHaveClass('h-9')
  })

  it('turns rows into cards on phones, keeping actions and selection reachable', async () => {
    vi.stubGlobal('matchMedia', (query: string) => ({
      matches: !query.includes('min-width'),
      media: query,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
    }))
    const user = userEvent.setup()
    const open = vi.fn()
    render(<Table selectable rowActions={() => [{ label: 'Approve', onSelect: open }]} />)
    expect(screen.queryByRole('table')).toBeNull()
    const list = screen.getByRole('list', { name: 'Teams' })
    const cards = within(list).getAllByRole('listitem')
    expect(cards).toHaveLength(3)
    const lamplight = cards[0] as HTMLElement
    expect(within(lamplight).getByText('Members')).toBeInTheDocument()
    expect(
      within(lamplight).getByRole('checkbox', { name: 'Select Lamplight' }),
    ).toBeInTheDocument()
    await user.click(within(lamplight).getByRole('button', { name: 'Actions for Lamplight' }))
    await user.click(await screen.findByRole('menuitem', { name: 'Approve' }))
    expect(open).toHaveBeenCalledWith(teams[0])
    expect(await axe(document.body)).toHaveNoViolations()
  })
})

describe('<FilterChips>', () => {
  it('lists the filters with named remove buttons and a clear-all', async () => {
    const user = userEvent.setup()
    const onRemove = vi.fn()
    const onClearAll = vi.fn()
    render(
      <FilterChips
        filters={[
          { id: 'status', label: 'Status', value: 'Ready' },
          { id: 'event', label: 'Event', value: 'Amman Hack' },
        ]}
        onRemove={onRemove}
        onClearAll={onClearAll}
      />,
    )
    expect(screen.getByRole('list', { name: 'Filters' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Remove filter Status: Ready' }))
    expect(onRemove).toHaveBeenCalledWith('status')
    await user.click(screen.getByRole('button', { name: 'Clear all' }))
    expect(onClearAll).toHaveBeenCalledOnce()
    expect(await axe(document.body)).toHaveNoViolations()
  })
})
