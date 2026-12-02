import {
  ActivityIcon,
  BookOpenIcon,
  BotIcon,
  CircleUserIcon,
  CoinsIcon,
  FlagIcon,
  GaugeIcon,
  GitBranchIcon,
  InboxIcon,
  LayoutDashboardIcon,
  LogOutIcon,
  MoonIcon,
  PencilIcon,
  PlusIcon,
  SearchIcon,
  ShieldIcon,
  Trash2Icon,
  UserPlusIcon,
  UsersIcon,
} from 'lucide-react'
import { useState, type ReactNode } from 'react'

import { Avatar, AvatarGroup } from '../../components/ui/avatar'
import { Badge } from '../../components/ui/badge'
import { Breadcrumbs } from '../../components/ui/breadcrumbs'
import { Button } from '../../components/ui/button'
import { Card, CardAction, CardDescription, CardHeader, CardTitle } from '../../components/ui/card'
import { CodeBlock } from '../../components/ui/code-block'
import { ConfirmButton } from '../../components/ui/confirm-dialog'
import { CopyField } from '../../components/ui/copy-button'
import { Countdown } from '../../components/ui/countdown'
import { DataTable, type DataTableColumn } from '../../components/ui/data-table'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuShortcut,
  DropdownMenuTrigger,
} from '../../components/ui/dropdown-menu'
import { EmptyState } from '../../components/ui/empty-state'
import { ErrorState } from '../../components/ui/error-state'
import { ErrorSummary } from '../../components/ui/error-summary'
import { FilterChips } from '../../components/ui/filter-chips'
import { FocusedLayout } from '../../components/ui/focused-layout'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { Meter } from '../../components/ui/meter'
import { OtpInput } from '../../components/ui/otp-input'
import { PageHeader } from '../../components/ui/page-header'
import { PasswordInput } from '../../components/ui/password-input'
import { SegmentedControl } from '../../components/ui/segmented-control'
import { Select } from '../../components/ui/select'
import { SettingsSection } from '../../components/ui/settings-section'
import {
  Sheet,
  SheetBody,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from '../../components/ui/sheet'
import { SidebarLayout, type SidebarGroup } from '../../components/ui/sidebar-layout'
import { Skeleton, SkeletonText } from '../../components/ui/skeleton'
import { Stat } from '../../components/ui/stat'
import { LiveStatus } from '../../components/ui/status-dot'
import { Stepper } from '../../components/ui/stepper'
import { StickyActionBar } from '../../components/ui/sticky-action-bar'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../../components/ui/tabs'
import { Timeline } from '../../components/ui/timeline'
import { toast } from '../../components/ui/toast'
import { Tooltip } from '../../components/ui/tooltip'
import type { Theme } from '../../theme/theme'

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="grid min-w-0 grid-cols-[minmax(0,1fr)] content-start gap-4">
      <h3 className="type-h3 text-foreground">{title}</h3>
      {children}
    </section>
  )
}

/** A quiet frame around a demo, with a caption naming the variant. */
function Demo({
  caption,
  children,
  className,
}: {
  caption?: string
  children: ReactNode
  className?: string
}) {
  return (
    <div className={className}>
      {caption && <p className="mb-2 text-xs font-medium text-muted-foreground">{caption}</p>}
      {children}
    </div>
  )
}

interface TeamRow {
  id: string
  name: string
  event: string
  members: number
  usage: number
  status: 'Ready' | 'Needs attention' | 'Setting up' | 'Blocked'
}

const teamRows: TeamRow[] = [
  {
    id: 't1',
    name: 'Lamplight',
    event: 'Beirut Build Night',
    members: 4,
    usage: 72,
    status: 'Ready',
  },
  {
    id: 't2',
    name: 'Mustard Seed',
    event: 'Beirut Build Night',
    members: 3,
    usage: 91,
    status: 'Needs attention',
  },
  {
    id: 't3',
    name: 'Open Table',
    event: 'Amman Hack',
    members: 5,
    usage: 18,
    status: 'Setting up',
  },
  { id: 't4', name: 'Salt & Light', event: 'Amman Hack', members: 2, usage: 0, status: 'Blocked' },
  {
    id: 't5',
    name: 'Good Soil',
    event: 'Beirut Build Night',
    members: 6,
    usage: 44,
    status: 'Ready',
  },
  { id: 't6', name: 'Cornerstone', event: 'Cairo Create', members: 4, usage: 63, status: 'Ready' },
  {
    id: 't7',
    name: 'Wellspring',
    event: 'Cairo Create',
    members: 3,
    usage: 27,
    status: 'Setting up',
  },
]

const statusVariant = {
  Ready: 'success',
  'Needs attention': 'warning',
  'Setting up': 'info',
  Blocked: 'destructive',
} as const

const teamColumns: DataTableColumn<TeamRow>[] = [
  { id: 'name', header: 'Team', rowHeader: true, cell: (r) => r.name, sortValue: (r) => r.name },
  {
    id: 'event',
    header: 'Event',
    cell: (r) => r.event,
    sortValue: (r) => r.event,
    hideOnPhone: true,
  },
  {
    id: 'members',
    header: 'Members',
    numeric: true,
    cell: (r) => r.members,
    sortValue: (r) => r.members,
  },
  {
    id: 'usage',
    header: 'AI usage',
    numeric: true,
    cell: (r) => `${String(r.usage)}%`,
    sortValue: (r) => r.usage,
  },
  {
    id: 'status',
    header: 'Status',
    cell: (r) => (
      <Badge variant={statusVariant[r.status]} dot>
        {r.status}
      </Badge>
    ),
    sortValue: (r) => r.status,
  },
]

function GalleryDataTable({ theme }: { theme: Theme }) {
  const [selected, setSelected] = useState<string[]>(['t2'])
  const [open, setOpen] = useState<TeamRow | null>(null)
  const [filters, setFilters] = useState([
    { id: 'event', label: 'Event', value: 'Beirut Build Night' },
    { id: 'status', label: 'Status', value: 'Any' },
  ])
  const [view, setView] = useState<'all' | 'attention'>('all')
  const rows = view === 'all' ? teamRows : teamRows.filter((r) => r.status !== 'Ready')
  return (
    <>
      <DataTable
        label={`Teams (${theme} example)`}
        data={rows}
        columns={teamColumns}
        getRowId={(r) => r.id}
        getRowLabel={(r) => r.name}
        selectable
        selectedIds={selected}
        onSelectedIdsChange={setSelected}
        onRowClick={setOpen}
        activeRowId={open?.id}
        initialSort={{ columnId: 'name', direction: 'ascending' }}
        pageSize={5}
        viewOptions
        rowActions={() => [
          { label: 'Open team', onSelect: setOpen, icon: <UsersIcon /> },
          {
            label: 'Rename',
            onSelect: () => toast('Rename isn’t part of this demo'),
            icon: <PencilIcon />,
          },
          {
            label: 'Remove team',
            destructive: true,
            onSelect: (r) => toast.error(`${r.name} would be removed`),
            icon: <Trash2Icon />,
          },
        ]}
        toolbar={
          <>
            <SegmentedControl
              label="Show teams"
              size="sm"
              value={view}
              onValueChange={setView}
              options={[
                { value: 'all', label: 'All', count: teamRows.length },
                {
                  value: 'attention',
                  label: 'Needs attention',
                  count: teamRows.filter((r) => r.status !== 'Ready').length,
                },
              ]}
            />
            <FilterChips
              filters={filters}
              onRemove={(id) => {
                setFilters((now) => now.filter((f) => f.id !== id))
              }}
              onClearAll={() => {
                setFilters([])
              }}
            />
          </>
        }
      />
      <Sheet
        open={open !== null}
        onOpenChange={(next) => {
          if (!next) setOpen(null)
        }}
      >
        <SheetContent size="lg">
          <SheetHeader>
            <SheetTitle>{open?.name}</SheetTitle>
            <SheetDescription>{open?.event}</SheetDescription>
          </SheetHeader>
          <SheetBody>
            <div className="grid grid-cols-2 gap-3">
              <Stat label="Members" value={open?.members ?? 0} />
              <Stat label="AI usage" value={`${String(open?.usage ?? 0)}%`} />
            </div>
            <Meter
              label="AI budget"
              value={open?.usage ?? 0}
              max={100}
              valueText={`$${String(open?.usage ?? 0)} of $100 used`}
            />
          </SheetBody>
          <SheetFooter>
            <SheetClose asChild>
              <Button variant="outline">Close</Button>
            </SheetClose>
            <Button>Manage team</Button>
          </SheetFooter>
        </SheetContent>
      </Sheet>
    </>
  )
}

const shellGroups: SidebarGroup[] = [
  {
    items: [
      { to: '/gallery', label: 'Your team', icon: <UsersIcon />, end: true },
      { to: '/gallery/events', label: 'Events', icon: <FlagIcon /> },
    ],
  },
  {
    label: 'Manage',
    items: [
      {
        to: '/gallery/console',
        label: 'Console',
        icon: <LayoutDashboardIcon />,
        badge: <Badge variant="warning">3</Badge>,
      },
      { to: '/gallery/admin', label: 'Admin', icon: <ShieldIcon /> },
      { to: '/gallery/ai', label: 'AI gateway', icon: <BotIcon /> },
    ],
  },
]

function ShellBrand({ collapsed = false }: { collapsed?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2 font-display text-[0.9375rem] font-medium text-foreground">
      <span
        aria-hidden="true"
        className="inline-flex size-6 items-center justify-center rounded-md bg-accent text-xs font-bold text-accent-foreground"
      >
        P
      </span>
      {!collapsed && 'PathCreators'}
      {collapsed && <span className="sr-only">PathCreators</span>}
    </span>
  )
}

function ShellPreview({
  theme,
  mode,
  collapsed = false,
}: {
  theme: Theme
  mode: 'desktop' | 'phone'
  collapsed?: boolean
}) {
  const name = `${theme}, ${mode}${collapsed ? ', collapsed' : ''}`
  return (
    <div
      className={
        mode === 'phone'
          ? 'h-[22rem] w-full max-w-[24rem] overflow-hidden rounded-lg border'
          : 'h-[26rem] overflow-hidden rounded-lg border'
      }
    >
      <SidebarLayout
        preview={mode}
        navLabel={`Example navigation (${name})`}
        defaultCollapsed={collapsed}
        className="h-full"
        brand={<ShellBrand />}
        brandCollapsed={<ShellBrand collapsed />}
        groups={shellGroups}
        account={{
          name: 'Rana Khoury',
          detail: 'FaithTech admin',
          menu: (
            <>
              <DropdownMenuLabel>rana@example.org</DropdownMenuLabel>
              <DropdownMenuItem>
                <CircleUserIcon /> Account
              </DropdownMenuItem>
              <DropdownMenuItem>
                <MoonIcon /> Theme
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem>
                <LogOutIcon /> Sign out
              </DropdownMenuItem>
            </>
          ),
        }}
      >
        <PageHeader
          titleAs="h4"
          title="Lamplight"
          description="Beirut Build Night · AI access open"
          breadcrumbs={
            <Breadcrumbs
              label={`Example breadcrumb (${name})`}
              items={[{ label: 'Events', to: '/gallery' }, { label: 'Lamplight' }]}
            />
          }
          actions={
            mode === 'desktop' && !collapsed ? (
              <Button size="sm">Invite teammate</Button>
            ) : undefined
          }
        />
        <div className="grid gap-3 sm:grid-cols-3">
          <Skeleton className="h-20" />
          <Skeleton className="h-20 max-sm:hidden" />
          <Skeleton className="h-20 max-sm:hidden" />
        </div>
      </SidebarLayout>
    </div>
  )
}

function GalleryOtp() {
  const [code, setCode] = useState('')
  const [done, setDone] = useState(false)
  return (
    <FormField
      label="6-digit code from the email"
      description={
        done ? 'Code complete. In the app, this signs you in.' : 'Paste the whole code, or type it.'
      }
    >
      <OtpInput
        label="6-digit code from the email"
        value={code}
        onChange={(value) => {
          setCode(value)
          setDone(false)
        }}
        onComplete={() => {
          setDone(true)
        }}
      />
    </FormField>
  )
}

function GalleryStickyBar() {
  return (
    <div className="relative overflow-hidden rounded-lg border bg-background">
      <div className="grid gap-2 p-4 pb-0 text-sm text-muted-foreground">
        <p>Step 3 of 6 · What are you building?</p>
        <Skeleton className="h-16" />
      </div>
      <StickyActionBar message="2 answers missing" className="mx-0 mt-4 sm:mx-0 sm:px-4">
        <Button variant="outline">Back</Button>
        <Button>Save and continue</Button>
      </StickyActionBar>
    </div>
  )
}

/** The foundation primitives (X-10), rendered once per theme by the gallery page. */
export function ShowcaseFoundations({ theme }: { theme: Theme }) {
  const [segment, setSegment] = useState<'live' | 'upcoming' | 'past'>('live')
  const in2h50 = new Date(Date.UTC(2026, 11, 2, 21, 50))
  const fixedNow = new Date(Date.UTC(2026, 11, 2, 19, 0))
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-section">
      <Section title="App shell">
        <p className="max-w-prose text-sm text-muted-foreground">
          The signed-in app’s left sidebar: expanded, collapsed to an icon rail, and the phone top
          bar that opens the same navigation in a sheet.
        </p>
        <div className="grid grid-cols-[minmax(0,1fr)] gap-4">
          <Demo caption="Desktop, expanded">
            <ShellPreview theme={theme} mode="desktop" />
          </Demo>
          <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_auto]">
            <Demo caption="Desktop, collapsed">
              <ShellPreview theme={theme} mode="desktop" collapsed />
            </Demo>
            <Demo caption="Phone">
              <ShellPreview theme={theme} mode="phone" />
            </Demo>
          </div>
        </div>
      </Section>

      <Section title="Page header">
        <div className="rounded-lg border bg-background p-card">
          <PageHeader
            titleAs="h4"
            title="Beirut Build Night"
            meta={
              <Badge variant="success" dot>
                Live
              </Badge>
            }
            description="12 teams · ends at 10 pm"
            breadcrumbs={
              <Breadcrumbs
                label={`Breadcrumb (${theme} example)`}
                items={[{ label: 'Events', to: '/gallery' }, { label: 'Beirut Build Night' }]}
              />
            }
            actions={
              <>
                <Button variant="outline">Export</Button>
                <Button>
                  <PlusIcon aria-hidden="true" />
                  New team
                </Button>
              </>
            }
            divider={false}
            className="pb-0"
          />
        </div>
      </Section>

      <div className="grid grid-cols-[minmax(0,1fr)] gap-section lg:grid-cols-[repeat(2,minmax(0,1fr))]">
        <Section title="Tabs">
          <Tabs defaultValue="overview">
            <TabsList>
              <TabsTrigger value="overview">Overview</TabsTrigger>
              <TabsTrigger value="people">People</TabsTrigger>
              <TabsTrigger value="repo">Repository</TabsTrigger>
            </TabsList>
            <TabsContent value="overview" className="text-sm text-muted-foreground">
              Everything about your team tonight.
            </TabsContent>
            <TabsContent value="people" className="text-sm text-muted-foreground">
              Four people, one invite pending.
            </TabsContent>
            <TabsContent value="repo" className="text-sm text-muted-foreground">
              lamplight-build-night on GitHub.
            </TabsContent>
          </Tabs>
          <Tabs defaultValue="week" variant="segmented">
            <TabsList aria-label="Range">
              <TabsTrigger value="day">Today</TabsTrigger>
              <TabsTrigger value="week">This week</TabsTrigger>
              <TabsTrigger value="all">All time</TabsTrigger>
            </TabsList>
            <TabsContent value="day" className="text-sm text-muted-foreground">
              3 help requests today.
            </TabsContent>
            <TabsContent value="week" className="text-sm text-muted-foreground">
              14 help requests this week.
            </TabsContent>
            <TabsContent value="all" className="text-sm text-muted-foreground">
              52 help requests in total.
            </TabsContent>
          </Tabs>
        </Section>

        <Section title="Segmented control">
          <SegmentedControl
            label="Show events"
            value={segment}
            onValueChange={setSegment}
            options={[
              { value: 'live', label: 'Live', count: 1 },
              { value: 'upcoming', label: 'Upcoming', count: 3 },
              { value: 'past', label: 'Past' },
            ]}
          />
          <p className="text-sm text-muted-foreground">Showing {segment} events.</p>
        </Section>

        <Section title="Menus and tooltips">
          <div className="flex flex-wrap items-center gap-2">
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="outline">Team actions</Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start">
                <DropdownMenuLabel>Lamplight</DropdownMenuLabel>
                <DropdownMenuItem>
                  <UserPlusIcon /> Invite teammate
                  <DropdownMenuShortcut>I</DropdownMenuShortcut>
                </DropdownMenuItem>
                <DropdownMenuItem>
                  <GitBranchIcon /> Open repository
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuItem variant="destructive">
                  <Trash2Icon /> Leave team
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
            <Tooltip content="Search teams" side="top">
              <Button variant="ghost" size="icon" aria-label="Search teams">
                <SearchIcon aria-hidden="true" />
              </Button>
            </Tooltip>
          </div>
        </Section>

        <Section title="Sheets">
          <div className="flex flex-wrap gap-2">
            <Sheet>
              <SheetTrigger asChild>
                <Button variant="outline">Ask for help</Button>
              </SheetTrigger>
              <SheetContent>
                <SheetHeader>
                  <SheetTitle>Ask for help</SheetTitle>
                  <SheetDescription>A mentor sees this within a few minutes.</SheetDescription>
                </SheetHeader>
                <SheetBody>
                  <FormField label="What do you need?">
                    <Input />
                  </FormField>
                </SheetBody>
                <SheetFooter>
                  <SheetClose asChild>
                    <Button variant="outline">Cancel</Button>
                  </SheetClose>
                  <Button>Send request</Button>
                </SheetFooter>
              </SheetContent>
            </Sheet>
          </div>
        </Section>

        <Section title="Avatars">
          <div className="flex flex-wrap items-center gap-4">
            <Avatar name="Rana Khoury" size="lg" decorative={false} />
            <Avatar name="Maya Haddad" decorative={false} />
            <Avatar name="Sami" size="sm" decorative={false} />
            <AvatarGroup
              people={[
                { name: 'Rana Khoury' },
                { name: 'Maya Haddad' },
                { name: 'Elias Saba' },
                { name: 'Nour Aziz' },
                { name: 'Karim Daher' },
                { name: 'Lea Mansour' },
              ]}
            />
          </div>
        </Section>

        <Section title="Skeletons">
          <div className="flex items-center gap-3" aria-hidden="true">
            <Skeleton className="size-10 rounded-full" />
            <SkeletonText lines={2} className="flex-1" />
          </div>
          <Skeleton className="h-24" />
        </Section>

        <Section title="Toasts">
          <div className="flex flex-wrap gap-2">
            <Button
              variant="outline"
              onClick={() => {
                toast.success('Team name saved', { description: 'Your teammates see it now.' })
              }}
            >
              Show a success toast
            </Button>
            <Button
              variant="outline"
              onClick={() => {
                toast('Invite sent to maya@example.org', {
                  action: { label: 'Undo', onClick: () => undefined },
                })
              }}
            >
              Show a toast with an action
            </Button>
          </div>
        </Section>

        <Section title="Status">
          <div className="flex flex-wrap gap-2">
            <LiveStatus status="pending">Queued</LiveStatus>
            <LiveStatus status="running">Creating repository</LiveStatus>
            <LiveStatus status="success">Ready</LiveStatus>
            <LiveStatus status="warning">Over budget soon</LiveStatus>
            <LiveStatus status="failed">Failed</LiveStatus>
          </div>
          <p className="text-sm text-muted-foreground">
            Build night ends in{' '}
            <Countdown to={in2h50} now={fixedNow} className="font-medium text-foreground" />.
          </p>
        </Section>
      </div>

      <Section title="Stats">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Stat
            label="Teams ready"
            icon={<UsersIcon />}
            value="9 / 12"
            delta={{ value: '+3', direction: 'up', label: 'in the last hour' }}
            trend={[2, 3, 3, 5, 6, 6, 9]}
          />
          <Stat
            label="AI spend"
            icon={<CoinsIcon />}
            value="$184"
            delta={{ value: '12%', direction: 'up', tone: 'negative', label: 'vs last event' }}
            trend={[20, 42, 61, 90, 120, 150, 184]}
          />
          <Stat
            label="Help requests"
            icon={<InboxIcon />}
            value="4"
            hint="2 waiting for a mentor"
          />
          <Stat
            label="Median response"
            icon={<ActivityIcon />}
            value="3 min"
            delta={{ value: '0', direction: 'flat', label: 'since yesterday' }}
          />
        </div>
      </Section>

      <div className="grid grid-cols-[minmax(0,1fr)] gap-section lg:grid-cols-[repeat(2,minmax(0,1fr))]">
        <Section title="Meters">
          <div className="grid gap-5">
            <Meter label="AI budget" value={18} max={50} valueText="$18 of $50 used" />
            <Meter label="Tokens today" value={41_000} max={50_000} valueText="41,000 of 50,000" />
            <Meter label="Requests this hour" value={600} max={600} valueText="600 of 600" />
          </div>
        </Section>

        <Section title="Stepper">
          <Stepper
            label="Intake steps"
            current={2}
            onStepClick={() => undefined}
            steps={[
              { id: 'you', label: 'About you' },
              { id: 'laptop', label: 'Laptop', state: 'attention' },
              { id: 'idea', label: 'Your idea' },
              { id: 'github', label: 'GitHub' },
              { id: 'review', label: 'Review' },
            ]}
          />
        </Section>

        <Section title="Copy and code">
          <div className="grid gap-3">
            <FormField label="Invite link">
              <CopyField
                label="Invite link"
                value="https://pathcreators.app/join/lamplight-7f3k9"
                copiedMessage="Invite link copied"
              />
            </FormField>
            <CodeBlock
              label={`Install command (${theme} example)`}
              title="Terminal"
              prompt
              code={'npm install -g @faithtech/creator\ncreator login'}
            />
          </div>
        </Section>

        <Section title="Password and code inputs">
          <div className="grid grid-cols-[minmax(0,1fr)] gap-4">
            <FormField label="New password">
              <PasswordInput
                autoComplete="new-password"
                strength={{ min: 12 }}
                defaultValue="lamplight"
              />
            </FormField>
            <GalleryOtp />
          </div>
        </Section>

        <Section title="Timeline">
          <Timeline
            label={`Audit log (${theme} example)`}
            items={[
              {
                id: '1',
                title: 'Rana approved Lamplight',
                time: { dateTime: '2026-12-02T18:04:00Z', label: '6:04 pm' },
                tone: 'success',
                icon: <FlagIcon />,
              },
              {
                id: '2',
                title: 'AI budget raised to $50',
                description: 'For every team at Beirut Build Night.',
                time: { dateTime: '2026-12-02T17:40:00Z', label: '5:40 pm' },
                icon: <GaugeIcon />,
              },
              {
                id: '3',
                title: 'Maya removed a key',
                time: { dateTime: '2026-12-02T17:12:00Z', label: '5:12 pm' },
                tone: 'destructive',
                icon: <Trash2Icon />,
              },
            ]}
          />
        </Section>

        <Section title="Error summary">
          <ErrorSummary
            focusOnMount={false}
            title="Fix 2 answers to continue"
            errors={[
              { fieldId: `${theme}-gallery-repo`, message: 'Add a repository name' },
              { fieldId: `${theme}-gallery-zone`, message: 'Pick the event’s time zone' },
            ]}
          />
          <div className="grid gap-3 sm:grid-cols-2">
            <FormField label="Repository name" error="Add a repository name">
              <Input id={`${theme}-gallery-repo`} />
            </FormField>
            <FormField label="Time zone" error="Pick the event’s time zone">
              <Select id={`${theme}-gallery-zone`} defaultValue="">
                <option value="" disabled>
                  Choose…
                </option>
                <option>Beirut</option>
              </Select>
            </FormField>
          </div>
        </Section>
      </div>

      <Section title="Data table">
        <GalleryDataTable theme={theme} />
      </Section>

      <Section title="Action bars">
        <GalleryStickyBar />
      </Section>

      <Section title="Settings">
        <div className="rounded-lg border bg-background px-card">
          <SettingsSection
            headingLevel={4}
            landmark={false}
            title="Event details"
            description="What teams see on the event page."
            footer={<Button size="sm">Save details</Button>}
          >
            <FormField label="Event name">
              <Input defaultValue="Beirut Build Night" />
            </FormField>
          </SettingsSection>
          <SettingsSection
            headingLevel={4}
            landmark={false}
            tone="danger"
            title="Delete event"
            description="Removes every team, repository link and answer. This can’t be undone."
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-sm text-muted-foreground">12 teams and 48 people are in it.</p>
              <ConfirmButton
                label="Delete event"
                accessibleLabel="Delete event Beirut Build Night"
                variant="destructive"
                destructive
                title="Delete Beirut Build Night?"
                description="Teams lose their page and their AI access straight away."
                impact="12 teams, 48 people and 12 repositories are affected."
                confirmText="Beirut Build Night"
                confirmLabel="Delete event"
                pendingLabel="Deleting…"
                onConfirm={() => Promise.resolve()}
              />
            </div>
          </SettingsSection>
        </div>
      </Section>

      <div className="grid grid-cols-[minmax(0,1fr)] gap-section lg:grid-cols-[repeat(2,minmax(0,1fr))]">
        <Section title="Focused layout">
          <div className="rounded-lg border bg-background px-4">
            <FocusedLayout
              titleAs="h4"
              eyebrow="Beirut Build Night"
              title="Join Lamplight"
              description="Rana invited you. You can leave any time."
              className="py-6 sm:py-6"
            >
              <Button className="w-full" size="lg">
                Join team
              </Button>
            </FocusedLayout>
          </div>
        </Section>

        <Section title="Error page">
          <div className="rounded-lg border bg-background px-card">
            <ErrorState
              headingLevel={4}
              code="404"
              title="We can’t find that page"
              reason="The link may be old, or the page moved. Check the address, or start from your team."
              primaryAction={<Button>Go to your team</Button>}
              secondaryAction={<Button variant="ghost">Get help</Button>}
              className="py-8 sm:py-10"
            />
          </div>
        </Section>
      </div>

      <Section title="Cards with actions">
        <div className="grid gap-3 sm:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle as="h4" size="sm">
                Repository
              </CardTitle>
              <CardDescription>lamplight-build-night · updated 4 min ago</CardDescription>
              <CardAction>
                <Button variant="ghost" size="icon-sm" aria-label="Open the repository">
                  <BookOpenIcon aria-hidden="true" />
                </Button>
              </CardAction>
            </CardHeader>
          </Card>
          <Card elevation="raised">
            <CardHeader>
              <CardTitle as="h4" size="sm">
                Raised card (e1)
              </CardTitle>
              <CardDescription>For something that floats over the page.</CardDescription>
            </CardHeader>
          </Card>
        </div>
        <EmptyState
          headingLevel={4}
          icon={<UsersIcon />}
          title="No teams match"
          description="Try another filter, or clear them to see every team."
          action={<Button variant="outline">Clear filters</Button>}
        />
      </Section>
    </div>
  )
}
