import {
  BellRingIcon,
  ClipboardCheckIcon,
  GaugeIcon,
  LifeBuoyIcon,
  MailPlusIcon,
  ReceiptIcon,
  RouteIcon,
  ScrollTextIcon,
  ServerIcon,
  UserRoundCheckIcon,
  UsersIcon,
  type LucideIcon,
} from 'lucide-react'

/**
 * The console's sections (C-01): one URL each, listed as children of "Console" in the left
 * sidebar. This file is the single list of them, deliberately free of components so the app
 * shell can read it for its navigation without loading the console: `console/nav.ts` globs it
 * and takes `consoleSections` (`label`, absolute `path`, `icon`, `end`).
 *
 * The event being looked at travels as `?event=<id>` (and is remembered per browser), so the
 * plain links here open the same event the organiser was last looking at.
 *
 * A panel file (`panels/*.tsx`, `overview/*.tsx`) picks its section by `section` id; a new
 * section is one more line here.
 */
export type ConsoleSectionId =
  | 'overview'
  | 'teams'
  | 'help'
  | 'alerts'
  | 'people'
  | 'environments'
  | 'spend'
  | 'invites'
  | 'audit'
  | 'routing'
  | 'close-out'

export interface ConsoleSection {
  id: ConsoleSectionId
  /** The route below /console: '' is the overview (the index route). */
  route: string
  /** Absolute link, `/console/teams` (the shell's nav reads `label` and `path`). */
  path: string
  /** The same, as `to` for links. */
  to: string
  /** The sidebar label. */
  label: string
  /** The page title (h1). */
  title: string
  /** One line under the title: what the page is for. */
  description: string
  icon: LucideIcon
  /** Match the path exactly (the overview). */
  end?: boolean
}

function section(s: Omit<ConsoleSection, 'to' | 'path'>): ConsoleSection {
  const to = s.route ? `/console/${s.route}` : '/console'
  return { ...s, path: to, to }
}

export const consoleSections: readonly ConsoleSection[] = [
  section({
    id: 'overview',
    route: '',
    label: 'Overview',
    title: 'Overview',
    description: 'How the event is going: what needs you, and what changed lately.',
    icon: GaugeIcon,
    end: true,
  }),
  section({
    id: 'teams',
    route: 'teams',
    label: 'Teams',
    title: 'Teams',
    description: 'Every team’s readiness and usage. Open a team to act on it.',
    icon: UsersIcon,
  }),
  section({
    id: 'help',
    route: 'help',
    label: 'Help',
    title: 'Help requests',
    description: 'What teams asked for. Pick one up, answer it, resolve it.',
    icon: LifeBuoyIcon,
  }),
  section({
    id: 'alerts',
    route: 'alerts',
    label: 'Alerts',
    title: 'Alerts',
    description: 'Problems PathCreators noticed during the event, and where they are sent.',
    icon: BellRingIcon,
  }),
  section({
    id: 'people',
    route: 'people',
    label: 'Who is coming',
    title: 'Who is coming',
    description: 'Intake answers: who still needs a nudge, and the mix of skills and laptops.',
    icon: UserRoundCheckIcon,
  }),
  section({
    id: 'environments',
    route: 'environments',
    label: 'Environments',
    title: 'Team environments',
    description: 'Each approved team’s hosting space and database, with retry and repair.',
    icon: ServerIcon,
  }),
  section({
    id: 'spend',
    route: 'spend',
    label: 'Spend',
    title: 'Spend',
    description: 'What the teams cost: AI so far, and hosting estimated to the end.',
    icon: ReceiptIcon,
  }),
  section({
    id: 'invites',
    route: 'invites',
    label: 'Invite people',
    title: 'Invite people',
    description: 'Single-use links that let someone set up their account.',
    icon: MailPlusIcon,
  }),
  section({
    id: 'audit',
    route: 'audit',
    label: 'Audit log',
    title: 'Audit log',
    description: 'Every change people and PathCreators made, newest first.',
    icon: ScrollTextIcon,
  }),
  section({
    id: 'routing',
    route: 'routing',
    label: 'AI routing',
    title: 'AI upstreams and routing',
    description: 'Which upstream served each request, and this event’s routing.',
    icon: RouteIcon,
  }),
  section({
    id: 'close-out',
    route: 'close-out',
    label: 'Close-out',
    title: 'Close-out',
    description: 'After the event: what happened to each team’s repository, app and database.',
    icon: ClipboardCheckIcon,
  }),
]

/** The sections as sidebar sub-items (`SidebarItem['children']`). */
export const consoleNavChildren: { to: string; label: string; end?: boolean }[] =
  consoleSections.map(({ to, label, end }) => (end ? { to, label, end } : { to, label }))

export function sectionById(id: ConsoleSectionId): ConsoleSection {
  const found = consoleSections.find((s) => s.id === id)
  if (!found) throw new Error(`Unknown console section ${id}`)
  return found
}

/**
 * Old one-page anchors (`/console#panel-help-inbox`, as in emails and bookmarks) and the
 * section that replaced each.
 */
export const LEGACY_ANCHORS: Readonly<Record<string, ConsoleSectionId>> = {
  'panel-team-overview': 'teams',
  'panel-intake-summary': 'people',
  'panel-audit-log': 'audit',
  'panel-alerts': 'alerts',
  'panel-help-inbox': 'help',
  'panel-team-environments': 'environments',
  'panel-spend': 'spend',
  'panel-close-report': 'close-out',
  'panel-invite-people': 'invites',
  'panel-ai-routing': 'routing',
}
