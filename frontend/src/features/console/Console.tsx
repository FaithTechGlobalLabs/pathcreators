import { Navigate, Outlet, useInRouterContext, useLocation } from 'react-router'

import { ConsoleEventProvider } from './layout/ConsoleEvent'
import { ConsoleSectionPage, StackedPanels } from './layout/ConsoleLayout'
import { ActionStatusProvider } from './overview/_action-status-view'
import { panelsFor, type ConsolePanel } from './registry'
import { LEGACY_ANCHORS, sectionById, type ConsoleSectionId } from './sections'

/**
 * The event manager console (C-01): routed sections under /console, each its own page, all
 * sharing the event chosen in the page header (`ConsoleEventProvider`).
 *
 * Given `panels`, it shows just those panels one after another (tests render one panel this
 * way, without the routes).
 */
export function Console({ panels }: { panels?: ConsolePanel[] }) {
  return (
    <ConsoleEventProvider>
      {/* One host for every action's confirmation, so the page header, a table row and the
          team drawer can all open them (and they outlive the button that opened them). */}
      <ActionStatusProvider>
        {panels ? <StackedPanels panels={panels} /> : <ConsoleOutlet />}
      </ActionStatusProvider>
    </ConsoleEventProvider>
  )
}

function ConsoleOutlet() {
  if (!useInRouterContext()) return null
  return <RoutedOutlet />
}

/** Old one-page links (`/console#panel-help-inbox`) open the section that replaced the panel. */
function RoutedOutlet() {
  const { hash, search } = useLocation()
  const section = LEGACY_ANCHORS[hash.replace(/^#/, '')]
  if (section) return <Navigate to={`${sectionById(section).to}${search}`} replace />
  return <Outlet />
}

/** One section's page, with the panels registered for it. */
export function ConsoleSection({
  section,
  panels,
}: {
  section: ConsoleSectionId
  panels?: ConsolePanel[]
}) {
  return <ConsoleSectionPage section={section} panels={panels ?? panelsFor(section)} />
}
