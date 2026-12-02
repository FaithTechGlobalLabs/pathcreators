import { RotateCwIcon } from 'lucide-react'
import { useEffect, useMemo, useRef } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router'

import { ApiError } from '../../app/auth/session'
import { NotFoundState } from '../../app/NotFound'
import { cn } from '../../components/cn'
import { Button } from '../../components/ui/button'
import { buttonVariants } from '../../components/ui/button-variants'
import { ErrorState } from '../../components/ui/error-state'
import { focusRing } from '../../components/ui/styles'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../../components/ui/tabs'
import { useTabParam } from '../../components/ui/use-tab-param'
import { errorMessage, useTeam, type TeamPageState } from '../teams/api'
import { ALL_TABS, arrangeTabs, sectionHeadingId } from './layout/arrange'
import { goToSection, sectionHref, SectionsOnPage, type SectionOnPage } from './layout/sectionNav'
import { TeamHeader } from './layout/TeamHeader'
import { TeamPageSkeleton } from './layout/TeamPageSkeleton'
import { TeamOverview } from './overview/TeamOverview'
import { teamPageSections, type TeamPageSection, type TeamPageTab } from './registry'

/** Tabs whose main section is a wide table: no side column beside it (#2). */
const FULL_WIDTH_TABS: ReadonlySet<TeamPageTab> = new Set(['team'])

/**
 * /teams/:teamId, the builder's home during an event: the header (name, status, where the event
 * is, Get help), then tabs (`?tab=`): Overview (the next step and the team at a glance, then
 * the checklist), Build, Ideas, Team, Help and, for the leader, Settings. Each tab holds the
 * registered sections (`sections/*.tsx`) this person may see, in the order their role needs
 * (`layout/arrange.ts`). Sections read the team themselves with `useTeam(teamId)` (one shared
 * request). Each section's heading is a link target (`?tab=…#section-<id>`) that takes focus.
 */
export function TeamPage({ sections = teamPageSections }: { sections?: TeamPageSection[] }) {
  const { teamId = '' } = useParams()
  const location = useLocation()
  const navigate = useNavigate()
  const notice = (location.state as TeamPageState | null)?.notice
  const team = useTeam(teamId)
  const tabs = useMemo(
    () => (team.data ? arrangeTabs(sections, team.data) : []),
    [sections, team.data],
  )
  const [tabParam, setTab] = useTabParam<TeamPageTab>('overview', ALL_TABS)
  const active = tabs.some((t) => t.tab === tabParam) ? tabParam : 'overview'
  const onPage = useMemo(
    () =>
      new Map<string, SectionOnPage>(
        tabs.flatMap((t) =>
          t.sections.map(
            (s) =>
              [s.id, { title: s.title, linkLabel: s.linkLabel ?? s.title, tab: t.tab }] as const,
          ),
        ),
      ),
    [tabs],
  )

  // Whenever the address names a section (`#section-<id>`: a link from an email, Back and
  // Forward, a link on this page), open its tab, then go there and move focus to it.
  const followed = useRef<string | null>(null)
  useEffect(() => {
    if (tabs.length === 0 || !location.hash.startsWith('#section-')) return
    const id = location.hash.slice('#section-'.length)
    const section = onPage.get(id)
    if (section && section.tab !== active) {
      void navigate(sectionHref(id, section.tab, location.search), {
        replace: true,
        preventScrollReset: true,
        state: location.state as unknown,
      })
      return
    }
    const visit = `${location.key}${location.hash}`
    if (followed.current === visit) return
    // The tab's content appears a moment after the tab changes: try again until it is there.
    let tries = 0
    let timer: ReturnType<typeof setTimeout> | undefined
    const attempt = () => {
      if (goToSection(id)) {
        followed.current = visit
        return
      }
      if (++tries > 20) return
      timer = setTimeout(attempt, 16)
    }
    attempt()
    return () => {
      clearTimeout(timer)
    }
  }, [tabs, onPage, active, location, navigate])

  if (team.isPending) return <TeamPageSkeleton />
  if (team.isError) {
    const missing = team.error instanceof ApiError && team.error.status === 404
    return missing ? (
      <NotFoundState
        title="We can't find that team"
        reason="It may have been withdrawn, or you may not be on it. Ask your team leader to invite you, using the email address you signed in with."
        backTo="/teams"
        backLabel="Back to your teams"
      />
    ) : (
      <ErrorState
        title="We couldn't load your team"
        reason={<p role="alert">{errorMessage(team.error)}</p>}
        primaryAction={
          <Button onClick={() => void team.refetch()}>
            <RotateCwIcon aria-hidden="true" />
            Try again
          </Button>
        }
        secondaryAction={
          <Link to="/teams" className={buttonVariants({ variant: 'outline' })}>
            Back to your teams
          </Link>
        }
      />
    )
  }

  return (
    <SectionsOnPage value={onPage}>
      <div className="grid min-w-0 gap-6">
        <TeamHeader team={team.data} notice={notice} />
        <Tabs value={active} onValueChange={setTab} className="min-w-0 gap-6">
          <TabsList aria-label="Team page">
            {tabs.map((t) => (
              <TabsTrigger key={t.tab} value={t.tab} className="max-sm:h-11">
                {t.label}
              </TabsTrigger>
            ))}
          </TabsList>
          {tabs.map(({ tab, sections: inTab }) => {
            const main = inTab.filter((s) => s.column !== 'side')
            const side = inTab.filter((s) => s.column === 'side')
            return (
              <TabsContent key={tab} value={tab} className="grid min-w-0 gap-10" data-tab={tab}>
                {tab === 'overview' && <TeamOverview team={team.data} />}
                {side.length === 0 ? (
                  main.map((s) => <Section key={s.id} section={s} teamId={teamId} />)
                ) : FULL_WIDTH_TABS.has(tab) ? (
                  // A wide table (the members): it gets the page's width, the side sections
                  // sit under it, side by side on large screens.
                  <>
                    {main.map((s) => (
                      <Section key={s.id} section={s} teamId={teamId} />
                    ))}
                    <div className="grid min-w-0 gap-10 lg:grid-cols-2" data-column="side">
                      {side.map((s) => (
                        <Section key={s.id} section={s} teamId={teamId} />
                      ))}
                    </div>
                  </>
                ) : (
                  <div className="grid min-w-0 gap-10 lg:grid-cols-[minmax(0,1fr)_22rem] lg:items-start 2xl:grid-cols-[minmax(0,1fr)_26rem]">
                    <div className="grid min-w-0 gap-10">
                      {main.map((s) => (
                        <Section key={s.id} section={s} teamId={teamId} />
                      ))}
                    </div>
                    <div className="grid min-w-0 gap-10" data-column="side">
                      {side.map((s) => (
                        <Section key={s.id} section={s} teamId={teamId} />
                      ))}
                    </div>
                  </div>
                )}
              </TabsContent>
            )
          })}
        </Tabs>
      </div>
    </SectionsOnPage>
  )
}

/** One section: a region named by its heading, which links can focus (`#section-<id>`). */
function Section({ section, teamId }: { section: TeamPageSection; teamId: string }) {
  const { id, title, Component } = section
  return (
    <section
      aria-labelledby={sectionHeadingId(id)}
      data-section={id}
      className="grid min-w-0 content-start gap-4"
    >
      <h2
        id={sectionHeadingId(id)}
        tabIndex={-1}
        className={cn('type-h3 w-fit scroll-mt-6 rounded-sm text-foreground', focusRing)}
      >
        {title}
      </h2>
      <Component teamId={teamId} />
    </section>
  )
}
