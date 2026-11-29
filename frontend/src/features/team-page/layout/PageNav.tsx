import { useId } from 'react'

import { cn } from '../../../components/cn'
import { focusRing } from '../../../components/ui/styles'

import type { ArrangedGroup } from './arrange'
import { SectionLink } from './SectionLink'

const navLink = 'block py-1 text-foreground no-underline hover:underline'

function GroupedLinks({ groups }: { groups: ArrangedGroup[] }) {
  const baseId = useId()
  return (
    <ul className="space-y-4">
      {groups.map((g) => (
        <li key={g.group} className="space-y-1">
          <p
            id={`${baseId}-${g.group}`}
            className="text-xs font-semibold tracking-wide text-muted-foreground uppercase"
          >
            {g.label}
          </p>
          <ul aria-labelledby={`${baseId}-${g.group}`} className="text-sm">
            {g.sections.map((s) => (
              <li key={s.id}>
                <SectionLink to={s.id} className={navLink}>
                  {s.title}
                </SectionLink>
              </li>
            ))}
          </ul>
        </li>
      ))}
    </ul>
  )
}

/**
 * "On this page": every section this person sees, in their groups. A sticky column beside the
 * sections on wide screens; a closed disclosure above them on phones, so it costs one line.
 */
export function PageNav({ groups }: { groups: ArrangedGroup[] }) {
  return (
    <>
      <details className="group rounded-lg border bg-card lg:hidden">
        <summary
          className={cn(
            'flex min-h-11 cursor-pointer items-center rounded-lg px-4 font-medium',
            focusRing,
          )}
        >
          On this page
        </summary>
        <nav aria-label="On this page" className="border-t px-4 py-3">
          <GroupedLinks groups={groups} />
        </nav>
      </details>
      <nav
        aria-label="On this page"
        className="sticky top-6 hidden max-h-[calc(100vh-3rem)] space-y-3 overflow-y-auto pb-2 lg:block"
      >
        <p className="font-medium">On this page</p>
        <GroupedLinks groups={groups} />
      </nav>
    </>
  )
}
