import { LayoutDashboardIcon, UserPlusIcon } from 'lucide-react'
import type { ComponentType } from 'react'

import type { NavChild, NavItem } from '../../app/nav'
import { useCurrentUser } from '../../app/auth/session'
import { attentionTotal, useHome } from '../home/api'

/**
 * The console's sub-pages, from `sections.ts` once the console is split into routed sections
 * (each `{ label, path, icon?, badge? }`). Read with a glob, so the nav works with or without it:
 * no file, no children.
 */
interface ConsoleSection {
  label: string
  path: string
  icon?: ComponentType
  badge?: string
  end?: boolean
}

const sectionModules = import.meta.glob<Record<string, unknown>>('./sections.ts', { eager: true })

function isSection(value: unknown): value is ConsoleSection {
  return (
    typeof value === 'object' &&
    value !== null &&
    typeof (value as ConsoleSection).label === 'string' &&
    typeof (value as ConsoleSection).path === 'string'
  )
}

/** The first exported list of sections in `sections.ts`, as nav children under `/console`. */
export function consoleChildren(modules: Record<string, Record<string, unknown>>): NavChild[] {
  for (const mod of Object.values(modules)) {
    for (const value of Object.values(mod)) {
      if (Array.isArray(value) && value.length > 0 && value.every(isSection)) {
        return value.map((section) => ({
          label: section.label,
          to: section.path.startsWith('/')
            ? section.path
            : `/console/${section.path.replace(/^\/+/, '')}`,
          end: section.end,
        }))
      }
    }
  }
  return []
}

/** What needs the manager across their live and upcoming events: approvals and open help. */
function useAttentionBadge() {
  const user = useCurrentUser()
  const home = useHome(user)
  return attentionTotal(home.data)
}

const children = consoleChildren(sectionModules)

export const nav: NavItem[] = [
  {
    id: 'console',
    label: 'Console',
    to: '/console',
    order: 30,
    group: 'manage',
    icon: LayoutDashboardIcon,
    roles: ['event-manager'],
    useBadge: useAttentionBadge,
    ...(children.length > 0 ? { children } : {}),
  },
  {
    // TODO(console): the invites section's own path once the console is split.
    id: 'invite-people',
    label: 'Invite people',
    to: '/console#panel-invite-people',
    order: 45,
    group: 'manage',
    icon: UserPlusIcon,
    roles: ['event-manager'],
  },
]
