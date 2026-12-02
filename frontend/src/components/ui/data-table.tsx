import {
  ArrowDownIcon,
  ArrowUpDownIcon,
  ArrowUpIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  EllipsisIcon,
  Settings2Icon,
} from 'lucide-react'
import { useMemo, useState, type MouseEvent, type ReactNode } from 'react'

import { cn } from '../cn'
import { Button } from './button'
import { Checkbox } from './checkbox'
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from './dropdown-menu'
import { focusRing } from './styles'
import { useMediaQuery } from './use-media-query'

type SortValue = string | number | null | undefined

export interface DataTableColumn<T> {
  id: string
  /** Column header, also the field label in the phone card. */
  header: string
  cell: (row: T) => ReactNode
  /** Makes the column sortable by this value. */
  sortValue?: (row: T) => SortValue
  /** Right-aligned with tabular figures (counts, money, percentages). */
  numeric?: boolean
  /** The row's name: a `th scope="row"`, and the title of the phone card. One column. */
  rowHeader?: boolean
  /** Can be hidden from the View menu (default true, except the row header). */
  hideable?: boolean
  /** Starts hidden (the View menu can show it). */
  defaultHidden?: boolean
  /** Left out of the phone card (secondary detail). */
  hideOnPhone?: boolean
  className?: string
}

export interface DataTableRowAction<T> {
  label: string
  onSelect: (row: T) => void
  icon?: ReactNode
  destructive?: boolean
  disabled?: boolean
}

export type SortDirection = 'ascending' | 'descending'
export interface DataTableSort {
  columnId: string
  direction: SortDirection
}

export interface DataTableProps<T> {
  data: T[]
  columns: DataTableColumn<T>[]
  getRowId: (row: T) => string
  /** The table's accessible name (a visually hidden caption): "Teams". */
  label: string
  /** The row's name in plain text, for checkbox and menu labels ("Lamplight"). */
  getRowLabel?: (row: T) => string
  /** A "…" menu at the end of each row (and in the corner of each phone card). */
  rowActions?: (row: T) => DataTableRowAction<T>[]
  /** Opens the row (e.g. a detail `Sheet`): the row header becomes a button. */
  onRowClick?: (row: T) => void
  /** The row shown as open (the one in the side drawer). */
  activeRowId?: string | null
  /** Checkboxes to pick rows. Controlled with `selectedIds` / `onSelectedIdsChange`. */
  selectable?: boolean
  selectedIds?: string[]
  onSelectedIdsChange?: (ids: string[]) => void
  /** Shown instead of the rows when `data` is empty (an `EmptyState`). */
  empty?: ReactNode
  initialSort?: DataTableSort
  /** Left of the toolbar: search, `SegmentedControl`, `FilterChips`. */
  toolbar?: ReactNode
  /** Adds the View menu (column visibility and density) to the toolbar. */
  viewOptions?: boolean
  defaultDensity?: 'comfortable' | 'compact'
  /** Rows per page; leave out to show every row. */
  pageSize?: number
  /** Below `sm`: rows become cards (default) or the table scrolls sideways. */
  phoneLayout?: 'cards' | 'scroll'
  /** Scroll inside the table with a sticky header (a CSS height, e.g. "28rem"). */
  maxHeight?: string
  className?: string
}

function compare(a: SortValue, b: SortValue): number {
  if (a === b) return 0
  if (a === null || a === undefined) return 1
  if (b === null || b === undefined) return -1
  if (typeof a === 'number' && typeof b === 'number') return a - b
  return String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: 'base' })
}

/** True when the click started on something interactive inside the row (a button, a link). */
function fromControl(event: MouseEvent) {
  return (event.target as HTMLElement).closest('a,button,input,select,textarea,[role=menuitem]')
}

/**
 * A data table: sortable headers (`aria-sort`), a sticky header, right-aligned numbers, a "…"
 * row-actions menu, optional row selection, a View menu (columns, density), pagination, an empty
 * state, and rows that open a detail panel. Below `sm` each row becomes a card whose actions stay
 * reachable (or the table scrolls sideways with an edge shadow).
 */
export function DataTable<T>({
  data,
  columns,
  getRowId,
  label,
  getRowLabel = getRowId,
  rowActions,
  onRowClick,
  activeRowId,
  selectable = false,
  selectedIds = [],
  onSelectedIdsChange,
  empty,
  initialSort,
  toolbar,
  viewOptions = false,
  defaultDensity = 'comfortable',
  pageSize,
  phoneLayout = 'cards',
  maxHeight,
  className,
}: DataTableProps<T>) {
  const [sort, setSort] = useState<DataTableSort | undefined>(initialSort)
  const [hidden, setHidden] = useState<string[]>(() =>
    columns.filter((c) => c.defaultHidden).map((c) => c.id),
  )
  const [density, setDensity] = useState(defaultDensity)
  const [page, setPage] = useState(0)
  const wide = useMediaQuery('(min-width: 40rem)')
  const asCards = phoneLayout === 'cards' && !wide

  const visible = columns.filter((c) => !hidden.includes(c.id))
  const sorted = useMemo(() => {
    const column = sort && columns.find((c) => c.id === sort.columnId)
    if (!sort || !column?.sortValue) return data
    const value = column.sortValue
    const sign = sort.direction === 'ascending' ? 1 : -1
    return [...data].sort((a, b) => sign * compare(value(a), value(b)))
  }, [data, columns, sort])

  const pages = pageSize ? Math.max(1, Math.ceil(sorted.length / pageSize)) : 1
  const current = Math.min(page, pages - 1)
  const rows = pageSize ? sorted.slice(current * pageSize, (current + 1) * pageSize) : sorted

  const selected = new Set(selectedIds)
  const pageIds = rows.map(getRowId)
  const pageSelected = pageIds.filter((id) => selected.has(id)).length
  const setSelected = (ids: Set<string>) => onSelectedIdsChange?.([...ids])
  const toggleRow = (id: string, on: boolean) => {
    const next = new Set(selected)
    if (on) next.add(id)
    else next.delete(id)
    setSelected(next)
  }
  const toggleAll = (on: boolean) => {
    const next = new Set(selected)
    for (const id of pageIds) {
      if (on) next.add(id)
      else next.delete(id)
    }
    setSelected(next)
  }

  const cycleSort = (columnId: string) => {
    setSort((now) =>
      now?.columnId !== columnId
        ? { columnId, direction: 'ascending' }
        : { columnId, direction: now.direction === 'ascending' ? 'descending' : 'ascending' },
    )
    setPage(0)
  }

  const rowHeader = columns.find((c) => c.rowHeader) ?? columns[0]
  const cellPad = density === 'compact' ? 'h-9 px-3 py-1.5' : 'h-12 px-3 py-2.5'

  const actionsMenu = (row: T) => {
    const actions = rowActions?.(row) ?? []
    if (actions.length === 0) return null
    return (
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="icon-sm" aria-label={`Actions for ${getRowLabel(row)}`}>
            <EllipsisIcon aria-hidden="true" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          {actions.map((action, i) => (
            <span key={action.label} className="contents">
              {action.destructive && i > 0 && !actions[i - 1]?.destructive && (
                <DropdownMenuSeparator />
              )}
              <DropdownMenuItem
                variant={action.destructive ? 'destructive' : 'default'}
                disabled={action.disabled}
                onSelect={() => {
                  action.onSelect(row)
                }}
              >
                {action.icon}
                {action.label}
              </DropdownMenuItem>
            </span>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
    )
  }

  const rowTitle = (row: T) => {
    const content = rowHeader?.cell(row)
    if (!onRowClick) return content
    return (
      <button
        type="button"
        onClick={() => {
          onRowClick(row)
        }}
        className={cn(
          'cursor-pointer rounded-sm text-left font-medium text-foreground underline-offset-4 hover:underline',
          focusRing,
        )}
      >
        {content}
      </button>
    )
  }

  const hideable = columns.filter((c) => c.hideable ?? !c.rowHeader)
  const showToolbar = toolbar !== undefined || viewOptions || (selectable && selected.size > 0)

  const toolbarNode = showToolbar && (
    <div className="flex flex-wrap items-center gap-2">
      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">{toolbar}</div>
      {selectable && selected.size > 0 && (
        <p className="text-sm text-muted-foreground" role="status">
          {selected.size} selected
        </p>
      )}
      {viewOptions && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="outline" size="sm">
              <Settings2Icon aria-hidden="true" />
              View
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-52">
            <DropdownMenuLabel>Density</DropdownMenuLabel>
            <DropdownMenuRadioGroup
              value={density}
              onValueChange={(value) => {
                setDensity(value === 'compact' ? 'compact' : 'comfortable')
              }}
            >
              <DropdownMenuRadioItem value="comfortable">Comfortable</DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="compact">Compact</DropdownMenuRadioItem>
            </DropdownMenuRadioGroup>
            {hideable.length > 0 && (
              <>
                <DropdownMenuSeparator />
                <DropdownMenuLabel>Columns</DropdownMenuLabel>
                {hideable.map((column) => (
                  <DropdownMenuCheckboxItem
                    key={column.id}
                    checked={!hidden.includes(column.id)}
                    onSelect={(event) => {
                      event.preventDefault()
                    }}
                    onCheckedChange={(on) => {
                      setHidden((now) =>
                        on ? now.filter((id) => id !== column.id) : [...now, column.id],
                      )
                    }}
                  >
                    {column.header}
                  </DropdownMenuCheckboxItem>
                ))}
              </>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </div>
  )

  const pagination = pageSize && sorted.length > pageSize && (
    <div className="flex items-center justify-between gap-3 text-sm text-muted-foreground">
      <p aria-live="polite">
        {current * pageSize + 1}–{Math.min(sorted.length, (current + 1) * pageSize)} of{' '}
        {sorted.length}
      </p>
      <div className="flex items-center gap-1">
        <Button
          variant="outline"
          size="icon-sm"
          aria-label="Previous page"
          disabled={current === 0}
          onClick={() => {
            setPage(current - 1)
          }}
        >
          <ChevronLeftIcon aria-hidden="true" />
        </Button>
        <span className="px-2 tabular-nums">
          Page {current + 1} of {pages}
        </span>
        <Button
          variant="outline"
          size="icon-sm"
          aria-label="Next page"
          disabled={current >= pages - 1}
          onClick={() => {
            setPage(current + 1)
          }}
        >
          <ChevronRightIcon aria-hidden="true" />
        </Button>
      </div>
    </div>
  )

  if (asCards) {
    const others = visible.filter((c) => c !== rowHeader && !c.hideOnPhone)
    return (
      <div
        data-slot="data-table"
        data-layout="cards"
        className={cn('grid min-w-0 grid-cols-[minmax(0,1fr)] gap-3', className)}
      >
        {toolbarNode}
        {rows.length === 0 ? (
          (empty ?? <p className="py-8 text-center text-sm text-muted-foreground">No results.</p>)
        ) : (
          <ul aria-label={label} className="grid grid-cols-[minmax(0,1fr)] gap-2">
            {rows.map((row) => {
              const id = getRowId(row)
              return (
                <li
                  key={id}
                  data-state={selected.has(id) || activeRowId === id ? 'selected' : undefined}
                  className="grid gap-3 rounded-lg border bg-card p-4 data-[state=selected]:border-border-strong data-[state=selected]:bg-surface-raised"
                >
                  <div className="flex items-start gap-3">
                    {selectable && (
                      <Checkbox
                        className="mt-0.5"
                        checked={selected.has(id)}
                        aria-label={`Select ${getRowLabel(row)}`}
                        onCheckedChange={(on) => {
                          toggleRow(id, on === true)
                        }}
                      />
                    )}
                    <div className="min-w-0 flex-1 font-medium">{rowTitle(row)}</div>
                    {rowActions && <div className="-my-1 -mr-1">{actionsMenu(row)}</div>}
                  </div>
                  {others.length > 0 && (
                    <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-sm">
                      {others.map((column) => (
                        <div key={column.id} className="contents">
                          <dt className="text-muted-foreground">{column.header}</dt>
                          <dd
                            className={cn('min-w-0 text-right', column.numeric && 'tabular-nums')}
                          >
                            {column.cell(row)}
                          </dd>
                        </div>
                      ))}
                    </dl>
                  )}
                </li>
              )
            })}
          </ul>
        )}
        {pagination}
      </div>
    )
  }

  const colCount = visible.length + (selectable ? 1 : 0) + (rowActions ? 1 : 0)
  return (
    <div
      data-slot="data-table"
      data-layout="table"
      className={cn('grid min-w-0 grid-cols-[minmax(0,1fr)] gap-3', className)}
    >
      {toolbarNode}
      <ScrollShadow maxHeight={maxHeight} label={label}>
        <table className="w-full caption-bottom border-separate border-spacing-0 text-sm">
          <caption className="sr-only">{label}</caption>
          <thead>
            <tr>
              {selectable && (
                <th scope="col" className={cn(headClass, 'w-10 pr-0')}>
                  <Checkbox
                    aria-label="Select all rows on this page"
                    checked={
                      pageSelected === 0
                        ? false
                        : pageSelected === pageIds.length
                          ? true
                          : 'indeterminate'
                    }
                    disabled={pageIds.length === 0}
                    onCheckedChange={(on) => {
                      toggleAll(on === true)
                    }}
                  />
                </th>
              )}
              {visible.map((column) => {
                const active = sort?.columnId === column.id
                const SortIcon = !active
                  ? ArrowUpDownIcon
                  : sort.direction === 'ascending'
                    ? ArrowUpIcon
                    : ArrowDownIcon
                return (
                  <th
                    key={column.id}
                    scope="col"
                    aria-sort={active ? sort.direction : undefined}
                    className={cn(headClass, column.numeric && 'text-right', column.className)}
                  >
                    {column.sortValue ? (
                      <button
                        type="button"
                        onClick={() => {
                          cycleSort(column.id)
                        }}
                        className={cn(
                          '-mx-1.5 inline-flex cursor-pointer items-center gap-1 rounded-md px-1.5 py-1 transition-colors hover:bg-hover hover:text-foreground',
                          active && 'text-foreground',
                          column.numeric && 'flex-row-reverse',
                          focusRing,
                        )}
                      >
                        {column.header}
                        <SortIcon
                          aria-hidden="true"
                          className={cn('size-3.5', !active && 'opacity-50')}
                        />
                      </button>
                    ) : (
                      column.header
                    )}
                  </th>
                )
              })}
              {rowActions && (
                <th scope="col" className={cn(headClass, 'w-12')}>
                  <span className="sr-only">Actions</span>
                </th>
              )}
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 ? (
              <tr>
                <td colSpan={colCount} className="p-4">
                  {empty ?? (
                    <p className="py-8 text-center text-sm text-muted-foreground">No results.</p>
                  )}
                </td>
              </tr>
            ) : (
              rows.map((row) => {
                const id = getRowId(row)
                return (
                  <tr
                    key={id}
                    data-state={selected.has(id) || activeRowId === id ? 'selected' : undefined}
                    onClick={
                      onRowClick
                        ? (event) => {
                            if (!fromControl(event)) onRowClick(row)
                          }
                        : undefined
                    }
                    className={cn(
                      'group/row transition-colors hover:bg-hover data-[state=selected]:bg-hover',
                      onRowClick && 'cursor-pointer',
                    )}
                  >
                    {selectable && (
                      <td className={cn(cellClass, cellPad, 'w-10 pr-0')}>
                        <Checkbox
                          checked={selected.has(id)}
                          aria-label={`Select ${getRowLabel(row)}`}
                          onCheckedChange={(on) => {
                            toggleRow(id, on === true)
                          }}
                        />
                      </td>
                    )}
                    {visible.map((column) => {
                      const content = column === rowHeader ? rowTitle(row) : column.cell(row)
                      const classes = cn(
                        cellClass,
                        cellPad,
                        column.numeric && 'text-right tabular-nums',
                        column === rowHeader && 'font-medium text-foreground',
                        column.className,
                      )
                      return column === rowHeader ? (
                        <th key={column.id} scope="row" className={cn(classes, 'text-left')}>
                          {content}
                        </th>
                      ) : (
                        <td key={column.id} className={classes}>
                          {content}
                        </td>
                      )
                    })}
                    {rowActions && (
                      <td className={cn(cellClass, cellPad, 'w-12 py-0 text-right')}>
                        {actionsMenu(row)}
                      </td>
                    )}
                  </tr>
                )
              })
            )}
          </tbody>
        </table>
      </ScrollShadow>
      {pagination}
    </div>
  )
}

const headClass =
  'sticky top-0 z-10 h-10 border-b bg-surface px-3 text-left align-middle text-xs font-medium whitespace-nowrap text-muted-foreground'
const cellClass = 'border-b align-middle font-normal group-last/row:border-b-0'

/**
 * The scrolling box: a bordered e0 surface, with a soft shadow on an edge that has more to
 * scroll to. A named, focusable region, so keyboard users can scroll it (WCAG 2.1.1).
 */
function ScrollShadow({
  children,
  maxHeight,
  label,
}: {
  children: ReactNode
  maxHeight?: string
  label: string
}) {
  const [edges, setEdges] = useState({ left: false, right: false })
  const measure = (el: HTMLDivElement | null) => {
    if (!el) return
    const left = el.scrollLeft > 0
    const right = el.scrollLeft + el.clientWidth < el.scrollWidth - 1
    if (left !== edges.left || right !== edges.right) setEdges({ left, right })
  }
  return (
    <div className="relative overflow-hidden rounded-lg border bg-surface">
      <div
        ref={measure}
        role="region"
        aria-label={label}
        // Focusable only when there is something to scroll to, so it isn't an empty Tab stop.
        tabIndex={edges.left || edges.right || maxHeight ? 0 : undefined}
        onScroll={(event) => {
          measure(event.currentTarget)
        }}
        style={maxHeight ? { maxHeight } : undefined}
        className={cn(
          'overflow-auto rounded-lg outline-hidden',
          'focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset',
        )}
      >
        {children}
      </div>
      <span
        aria-hidden="true"
        className={cn(
          'pointer-events-none absolute inset-y-0 left-0 w-6 bg-linear-to-r from-shadow-color to-transparent transition-opacity',
          edges.left ? 'opacity-100' : 'opacity-0',
        )}
      />
      <span
        aria-hidden="true"
        className={cn(
          'pointer-events-none absolute inset-y-0 right-0 w-6 bg-linear-to-l from-shadow-color to-transparent transition-opacity',
          edges.right ? 'opacity-100' : 'opacity-0',
        )}
      />
    </div>
  )
}
