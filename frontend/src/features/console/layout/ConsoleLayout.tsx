import { CalendarPlusIcon, CalendarX2Icon } from 'lucide-react'
import { useId, type ReactNode } from 'react'
import { Link, useInRouterContext, useSearchParams } from 'react-router'

import { cn } from '../../../components/cn'
import { Button } from '../../../components/ui/button'
import { EmptyState } from '../../../components/ui/empty-state'
import { PageHeader } from '../../../components/ui/page-header'
import { Skeleton } from '../../../components/ui/skeleton'
import { focusRing } from '../../../components/ui/styles'
import type { ConsolePanel } from '../registry'
import { consoleSections, sectionById, type ConsoleSectionId } from '../sections'
import { EVENT_PARAM, useConsoleEvent } from './console-event'
import { EventPicker } from './ConsoleEvent'
import { SectionError, SectionSkeleton } from './_states'

/**
 * One console page: its header (title, what it is for, the page's actions and the one event
 * picker), the section tabs on phones, then the section's panels for the chosen event. Loading,
 * failing and "no events" are handled here once, for every section (C-12).
 */
export function ConsoleSectionPage({
  section: sectionId,
  panels,
}: {
  section: ConsoleSectionId
  panels: ConsolePanel[]
}) {
  const section = sectionById(sectionId)
  const { status, event, retry } = useConsoleEvent()
  const actions = panels.flatMap((p) => (p.Actions ? [p.Actions] : []))
  return (
    <div className="grid min-w-0 grid-cols-[minmax(0,1fr)]">
      <PageHeader
        title={section.title}
        description={section.description}
        actions={
          status === 'loading' ? (
            <Skeleton className="h-10 w-64 max-w-full" />
          ) : event ? (
            <>
              {actions.map((Actions, i) => (
                <Actions key={i} />
              ))}
              <EventPicker />
            </>
          ) : undefined
        }
        className="pb-4"
      />
      <SectionTabs current={sectionId} />
      {status === 'loading' ? (
        <SectionSkeleton
          label="Loading your events"
          variant={sectionId === 'overview' ? 'cards' : sectionId === 'help' ? 'split' : 'rows'}
        />
      ) : status === 'error' ? (
        <SectionError title="We couldn’t load your events" onRetry={retry}>
          Check your connection, then try again.
        </SectionError>
      ) : !event ? (
        <NoEvents />
      ) : (
        <div key={event.id} className="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-section">
          {panels.length === 1 && panels[0] ? (
            <PanelBody panel={panels[0]} />
          ) : (
            panels.map((panel) => <TitledPanel key={panel.id} panel={panel} />)
          )}
        </div>
      )}
    </div>
  )
}

function PanelBody({ panel }: { panel: ConsolePanel }) {
  const { Component } = panel
  return <Component />
}

function TitledPanel({ panel }: { panel: ConsolePanel }) {
  const id = useId()
  return (
    // Not a landmark: a panel names its own regions (a table "Teams"), and two would clash.
    <div aria-labelledby={id} role="group" className="grid min-w-0 gap-4">
      <h2 id={id} className="type-h3">
        {panel.title}
      </h2>
      <PanelBody panel={panel} />
    </div>
  )
}

function NoEvents() {
  const routed = useInRouterContext()
  return (
    <EmptyState
      icon={<CalendarX2Icon />}
      headingLevel={2}
      title="You don’t manage any events yet"
      description="The console fills in once you manage an event. Create one, or ask a FaithTech admin to add you to one."
      action={
        routed ? (
          <Button asChild>
            <Link to="/events/new">
              <CalendarPlusIcon aria-hidden="true" />
              Create an event
            </Link>
          </Button>
        ) : undefined
      }
    />
  )
}

/**
 * The sections as scrollable tabs, on phones only: the left sidebar (the app shell) lists them
 * on wider screens, and is a menu away on a phone.
 */
function SectionTabs({ current }: { current: ConsoleSectionId }) {
  const routed = useInRouterContext()
  if (!routed) return null
  return <RoutedSectionTabs current={current} />
}

function RoutedSectionTabs({ current }: { current: ConsoleSectionId }) {
  const [params] = useSearchParams()
  const eventId = params.get(EVENT_PARAM)
  const search = eventId ? `?${EVENT_PARAM}=${encodeURIComponent(eventId)}` : ''
  return (
    <nav aria-label="Console sections" className="-mx-4 mb-5 md:hidden">
      <ul className="flex gap-1.5 overflow-x-auto px-4 pb-1 [scrollbar-width:none]">
        {consoleSections.map((s) => (
          <li key={s.id} className="shrink-0">
            <Link
              to={`${s.to}${search}`}
              aria-current={s.id === current ? 'page' : undefined}
              className={cn(
                'inline-flex h-10 items-center rounded-full border px-3.5 text-sm whitespace-nowrap transition-colors',
                s.id === current
                  ? 'border-border-strong bg-surface-raised font-medium text-foreground shadow-e1'
                  : 'text-muted-foreground hover:bg-hover hover:text-foreground',
                focusRing,
              )}
            >
              {s.label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  )
}

/** For the tests and the one-page fallback: several sections' panels, one after another. */
export function StackedPanels({ panels }: { panels: ConsolePanel[] }): ReactNode {
  const { status, event, retry } = useConsoleEvent()
  if (status === 'loading') return <SectionSkeleton label="Loading your events" />
  if (status === 'error') {
    return (
      <SectionError title="We couldn’t load your events" onRetry={retry}>
        Check your connection, then try again.
      </SectionError>
    )
  }
  if (!event) return <NoEvents />
  return (
    <div key={event.id} className="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-section">
      <div className="flex flex-wrap items-center gap-2">
        {panels.map(({ id, Actions }) => Actions && <Actions key={id} />)}
        <EventPicker className="w-fit" />
      </div>
      {panels.map((panel) => (
        <TitledPanel key={panel.id} panel={panel} />
      ))}
    </div>
  )
}
