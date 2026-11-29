import { useEffect, useMemo, useRef } from 'react'
import { useLocation, useParams } from 'react-router'

import { ApiError } from '../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { cn } from '../../components/cn'
import { focusRing } from '../../components/ui/styles'
import { errorMessage, useTeam, type TeamPageState } from '../teams/api'
import { arrangeSections, sectionHeadingId } from './layout/arrange'
import { PageNav } from './layout/PageNav'
import { goToSection, SectionsOnPage } from './layout/sectionNav'
import { TeamHeader } from './layout/TeamHeader'
import { teamPageSections, type TeamPageSection } from './registry'

/**
 * /teams/:teamId: the team's header, then every registered section (`sections/*.tsx`) this
 * person may see, grouped and ordered for their role (`layout/arrange.ts`), with an "On this
 * page" list beside them. Sections read the team themselves with `useTeam(teamId)` (one shared
 * request). Each section's heading is a link target (`#section-<id>`) that takes focus.
 */
export function TeamPage({ sections = teamPageSections }: { sections?: TeamPageSection[] }) {
  const { teamId = '' } = useParams()
  const location = useLocation()
  const notice = (location.state as TeamPageState | null)?.notice
  const team = useTeam(teamId)
  const groups = useMemo(
    () => (team.data ? arrangeSections(sections, team.data) : []),
    [sections, team.data],
  )
  const onPage = useMemo(
    () =>
      new Map(
        groups.flatMap((g) =>
          g.sections.map(
            (s) => [s.id, { title: s.title, linkLabel: s.linkLabel ?? s.title }] as const,
          ),
        ),
      ),
    [groups],
  )

  // Whenever the address names a section (`#section-<id>`: a link from an email, Back and
  // Forward, an in-page link), go there and move focus to it, once the sections are on the page.
  const followed = useRef<string | null>(null)
  useEffect(() => {
    if (groups.length === 0 || !location.hash.startsWith('#section-')) return
    const visit = `${location.key}${location.hash}`
    if (followed.current === visit) return
    followed.current = visit
    goToSection(location.hash.slice('#section-'.length))
  }, [groups, location.hash, location.key])

  if (team.isPending) {
    return (
      <div className="space-y-4">
        <h1 className="text-2xl">Your team page</h1>
        <p role="status" className="text-muted-foreground">
          Loading your team…
        </p>
      </div>
    )
  }
  if (team.isError) {
    const missing = team.error instanceof ApiError && team.error.status === 404
    return (
      <div className="space-y-4">
        <h1 className="text-2xl">{missing ? "We can't find that team" : 'Your team page'}</h1>
        <Alert variant="destructive" role="alert">
          <AlertTitle>
            {missing
              ? 'It may have been withdrawn, or you may not be on it. Ask your team leader to invite you, using the email address you signed in with.'
              : errorMessage(team.error)}
          </AlertTitle>
          {!missing && (
            <AlertDescription>
              <div>
                <Button variant="outline" size="sm" onClick={() => void team.refetch()}>
                  Try again
                </Button>
              </div>
            </AlertDescription>
          )}
        </Alert>
      </div>
    )
  }

  return (
    <SectionsOnPage value={onPage}>
      <div className="space-y-8">
        <TeamHeader team={team.data} notice={notice} />
        <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_14rem] lg:gap-12">
          <div className="lg:order-2">
            <PageNav groups={groups} />
          </div>
          <div className="min-w-0 space-y-12 lg:order-1">
            {groups.map(({ group, sections: inGroup }) => (
              <div key={group} data-group={group} className="space-y-12">
                {inGroup.map(({ id, title, Component }) => (
                  <section
                    key={id}
                    aria-labelledby={sectionHeadingId(id)}
                    data-section={id}
                    className="space-y-4"
                  >
                    <h2
                      id={sectionHeadingId(id)}
                      tabIndex={-1}
                      className={cn(
                        'scroll-mt-6 rounded-sm border-b pb-2 text-xl font-semibold',
                        focusRing,
                      )}
                    >
                      {title}
                    </h2>
                    <Component teamId={teamId} />
                  </section>
                ))}
              </div>
            ))}
          </div>
        </div>
      </div>
    </SectionsOnPage>
  )
}
