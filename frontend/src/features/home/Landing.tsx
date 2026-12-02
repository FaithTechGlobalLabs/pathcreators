import {
  BotIcon,
  CheckIcon,
  DatabaseIcon,
  GitBranchIcon,
  GlobeIcon,
  LifeBuoyIcon,
  PaletteIcon,
  StickyNoteIcon,
} from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'

import { signInPath } from '../../app/auth/paths'
import { BUILD_STORY_URL } from '../../app/PublicLayout'
import { BrandTile } from '../../app/Wordmark'
import { cn } from '../../components/cn'
import { Button } from '../../components/ui/button'
import { focusRing } from '../../components/ui/styles'
import { buildStats, formatCount, formatDays } from '../build-story/data'
import { InviteLinkForm } from './InviteLinkForm'

/**
 * `/` for visitors: what PathCreators is, how a build night goes, what a team gets, who it is
 * for, and the way in (sign in, or open the invite link you were sent). Every claim here is
 * something the app does today.
 */
export function Landing() {
  return (
    <div className="pb-8">
      <Hero />
      <div className="mx-auto grid w-full max-w-page gap-20 px-4 pt-16 sm:gap-28 sm:px-(--page-padding) sm:pt-24">
        <HowItWorks />
        <WhatYouGet />
        <WhoItsFor />
        <GetStarted />
      </div>
    </div>
  )
}

/** Dots every 48px, Pathfinder's "technical grid", fading out towards the edges. */
function GridBackdrop() {
  return (
    <div
      aria-hidden="true"
      className={cn(
        'pointer-events-none absolute inset-0 -z-10',
        'bg-[radial-gradient(var(--color-grid-dot)_1px,transparent_1px)] bg-size-[var(--grid-dot-size)_var(--grid-dot-size)]',
        'mask-[radial-gradient(ellipse_80%_70%_at_30%_40%,black_30%,transparent_80%)]',
      )}
    />
  )
}

function Hero() {
  return (
    <section aria-labelledby="landing-title" className="relative isolate overflow-hidden border-b">
      <GridBackdrop />
      <div className="mx-auto grid w-full max-w-page items-center gap-12 px-4 py-14 sm:px-(--page-padding) sm:py-20 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,0.85fr)] lg:gap-16 lg:py-28">
        <div className="grid justify-items-start gap-6">
          <p className="text-sm font-medium text-muted-foreground">
            For FaithTech Create build nights
          </p>
          <h1
            id="landing-title"
            className="max-w-[14ch] font-display text-[2.5rem] leading-[1.02] font-medium tracking-[-0.025em] text-foreground sm:text-6xl lg:text-[4.25rem]"
          >
            Your build night toolbox, ready before you arrive.
          </h1>
          <p className="max-w-[52ch] text-lg leading-7 text-muted-foreground">
            PathCreators sets every team up the same way: Claude for writing code, a repository and
            a live web address, a database, design inspiration and a shared board. Your organiser
            runs the event; your team builds.
          </p>
          <div className="flex w-full flex-col gap-3 pt-2 sm:w-auto sm:flex-row sm:items-center">
            <Button asChild size="lg" className="w-full sm:w-auto">
              <Link to={signInPath(null)}>Sign in</Link>
            </Button>
            <Button asChild size="lg" variant="outline" className="w-full sm:w-auto">
              <a href="#invite-link">Got an invite link? Open it</a>
            </Button>
          </div>
        </div>
        <TeamKit />
      </div>
    </section>
  )
}

const KIT: { icon: ReactNode; label: string; detail: string }[] = [
  { icon: <BotIcon />, label: 'Creator', detail: 'Claude on your laptop, on a shared AI budget' },
  { icon: <GitBranchIcon />, label: 'Repository', detail: 'Your team’s code on GitHub' },
  { icon: <GlobeIcon />, label: 'Live web address', detail: 'Deploy from your laptop' },
  { icon: <DatabaseIcon />, label: 'Database', detail: 'Postgres, ready to connect' },
  { icon: <StickyNoteIcon />, label: 'Miro board', detail: 'For the brainstorm' },
]

/**
 * The hero's one bold moment: what a team's kit looks like on the night, in Pathfinder's yellow
 * feature-card style. Decorative copy of the team page, so it is described once as an image.
 */
function TeamKit() {
  return (
    <figure className="relative w-full max-w-md justify-self-center lg:justify-self-end">
      <div className="rounded-lg bg-accent p-6 text-accent-foreground sm:p-7">
        <div className="flex items-start justify-between gap-4">
          <div className="grid gap-1">
            <p className="font-display text-2xl leading-tight font-medium">Your team</p>
            <p className="text-sm text-accent-foreground/75">Set up when the event starts</p>
          </div>
          <BrandTile className="size-9 rounded-lg bg-accent-foreground text-accent [&_svg]:size-5" />
        </div>
        <ul className="mt-6 grid gap-px overflow-hidden rounded-lg border border-accent-foreground/15 bg-accent-foreground/15">
          {KIT.map((item) => (
            <li
              key={item.label}
              className="flex items-center gap-3 bg-accent px-4 py-3 [&_svg]:size-4 [&_svg]:shrink-0"
            >
              <span aria-hidden="true">{item.icon}</span>
              <span className="grid min-w-0 flex-1">
                <span className="text-sm font-semibold">{item.label}</span>
                <span className="truncate text-xs text-accent-foreground/75">{item.detail}</span>
              </span>
              <CheckIcon aria-hidden="true" className="text-accent-foreground" />
            </li>
          ))}
        </ul>
      </div>
      <figcaption className="sr-only">
        What every team gets: Creator (it runs Claude Code), a repository, a live web address, a
        database and a Miro board.
      </figcaption>
    </figure>
  )
}

const STEPS: { title: string; body: string }[] = [
  {
    title: 'Open your invite',
    body: 'Your organiser or team leader sends you a link. Open it, set a password, and you are on the team.',
  },
  {
    title: 'Tell your team what you bring',
    body: 'A three-minute intake: your experience, your laptop, and your GitHub username if you will write code.',
  },
  {
    title: 'Build on the night',
    body: 'When the event starts, your repository, web address, database and AI access are ready. Connect Creator and start.',
  },
  {
    title: 'Ship it, and keep it',
    body: 'Deploy to your team’s address as often as you like. When the event ends, your code stays in your repository.',
  },
]

function SectionHeading({ id, title, lead }: { id: string; title: string; lead?: string }) {
  return (
    <div className="grid max-w-2xl content-start gap-3">
      <h2
        id={id}
        className="font-display text-3xl leading-tight font-medium text-foreground sm:text-4xl"
      >
        {title}
      </h2>
      {lead && <p className="text-base leading-7 text-muted-foreground">{lead}</p>}
    </div>
  )
}

function HowItWorks() {
  return (
    <section aria-labelledby="how-it-works" className="grid gap-10">
      <SectionHeading
        id="how-it-works"
        title="How a build night goes"
        lead="Most of the setup happens before anyone arrives, so the evening is for building."
      />
      <ol className="grid gap-px overflow-hidden rounded-lg border bg-border sm:grid-cols-2 lg:grid-cols-4">
        {STEPS.map((step, i) => (
          <li key={step.title} className="grid content-start gap-3 bg-background p-6">
            <span
              aria-hidden="true"
              className="font-display text-sm font-medium text-muted-foreground tabular-nums"
            >
              Step {i + 1}
            </span>
            <h3 className="type-h3 text-foreground">{step.title}</h3>
            <p className="text-sm leading-6 text-muted-foreground">{step.body}</p>
          </li>
        ))}
      </ol>
    </section>
  )
}

const FEATURES: { icon: ReactNode; title: string; body: string }[] = [
  {
    icon: <BotIcon />,
    title: 'Claude, with a budget',
    body: 'Builders use Claude through Creator. The team shares one AI budget, so nobody needs their own key.',
  },
  {
    icon: <GlobeIcon />,
    title: 'Hosting that is already there',
    body: 'A repository on GitHub, a web address for your app and a Postgres database, made for your team.',
  },
  {
    icon: <PaletteIcon />,
    title: 'Design inspiration',
    body: 'Search real app screens for ideas, and sketch the idea together on your team’s Miro board.',
  },
  {
    icon: <LifeBuoyIcon />,
    title: 'Help when you are stuck',
    body: 'Ask for help from your team page. Your event’s organisers see every request and answer it.',
  },
]

function WhatYouGet() {
  return (
    <section
      aria-labelledby="what-you-get"
      className="grid gap-10 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)] lg:gap-16"
    >
      <SectionHeading
        id="what-you-get"
        title="What your team gets"
        lead="The same kit for every team, so the night is about the idea, not the setup."
      />
      <ul className="grid gap-x-10 gap-y-10 sm:grid-cols-2">
        {FEATURES.map((feature) => (
          <li key={feature.title} className="grid content-start gap-3">
            <span
              aria-hidden="true"
              className="inline-flex size-10 items-center justify-center rounded-lg border bg-surface text-foreground [&_svg]:size-5"
            >
              {feature.icon}
            </span>
            <h3 className="type-h3 text-foreground">{feature.title}</h3>
            <p className="text-sm leading-6 text-muted-foreground">{feature.body}</p>
          </li>
        ))}
      </ul>
    </section>
  )
}

const AUDIENCES: { title: string; body: string }[] = [
  {
    title: 'Builders',
    body: 'Write code with Claude in your team’s repository and deploy it to your team’s address. One sign-in to Creator on your laptop and you are ready.',
  },
  {
    title: 'Team leaders',
    body: 'Register your team for an event, invite people with a link, and see who has finished their intake.',
  },
  {
    title: 'Event organisers',
    body: 'One console for approving teams, answering help requests, watching AI spend against a cap, and closing the event.',
  },
]

function WhoItsFor() {
  return (
    <section aria-labelledby="who-its-for" className="grid gap-10">
      <SectionHeading id="who-its-for" title="Who it is for" />
      <ul className="grid gap-6 md:grid-cols-3">
        {AUDIENCES.map((audience) => (
          <li key={audience.title} className="grid content-start gap-2 border-t pt-5">
            <h3 className="type-h3 text-foreground">{audience.title}</h3>
            <p className="text-sm leading-6 text-muted-foreground">{audience.body}</p>
          </li>
        ))}
      </ul>
    </section>
  )
}

function GetStarted() {
  const { effort, code } = buildStats
  return (
    <section
      aria-labelledby="get-started"
      className="grid gap-10 rounded-lg border bg-surface p-6 sm:p-10 lg:grid-cols-2 lg:gap-16"
    >
      <div className="grid content-start gap-4">
        <h2
          id="get-started"
          className="font-display text-3xl leading-tight font-medium sm:text-4xl"
        >
          Ready when your team is
        </h2>
        <p className="max-w-[48ch] text-base leading-7 text-muted-foreground">
          PathCreators is for people taking part in a FaithTech event. If you have an account, sign
          in. If someone sent you an invite link, open it here.
        </p>
        <div>
          <Button asChild size="lg" className="w-full sm:w-auto">
            <Link to={signInPath(null)}>Sign in</Link>
          </Button>
        </div>
        <p className="pt-4 text-sm leading-6 text-muted-foreground">
          PathCreators itself was built in {formatDays(effort.elapsed_days)} with Claude:{' '}
          {formatCount(code.total_lines)} lines of code.{' '}
          <Link
            to={BUILD_STORY_URL}
            className={cn('rounded-sm text-foreground underline underline-offset-4', focusRing)}
          >
            See how it was built
          </Link>
        </p>
      </div>
      <InviteLinkForm />
    </section>
  )
}
