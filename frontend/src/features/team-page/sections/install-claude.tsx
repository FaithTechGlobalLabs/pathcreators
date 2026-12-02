import { ChevronRightIcon } from 'lucide-react'
import { useState } from 'react'

import { cn } from '../../../components/cn'
import { Alert } from '../../../components/ui/alert'
import { CodeBlock } from '../../../components/ui/code-block'
import { focusRing } from '../../../components/ui/styles'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../../../components/ui/tabs'
import { useCreatorRelease, type CreatorRelease } from '../../device/api'
import { guessOs, type Os } from '../../device/os'
import { useReadiness } from '../../readiness/api'
import { useTeam, type Team } from '../../teams/api'
import { eventHasEnded } from '../layout/phase'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'
import { SectionSkeleton } from './_skeleton'

const OSES: { id: Os; label: string }[] = [
  { id: 'macos', label: 'macOS' },
  { id: 'windows', label: 'Windows' },
  { id: 'linux', label: 'Linux' },
]

const OPEN_TERMINAL: Record<Os, string> = {
  macos: 'Open Terminal: press Command and Space, type Terminal, then press Return.',
  windows: 'Open PowerShell: click Start, type PowerShell, then open Windows PowerShell.',
  linux: 'Open a terminal (on Ubuntu: press Ctrl, Alt and T together).',
}

function isBuilder(team: Team): boolean {
  return team.members.some((m) => m.user_id === team.my_user_id && m.is_builder)
}

/**
 * "Creator on your laptop" (TBX-02, INS-01): the one-line installer per OS, and what happens
 * next. Shown to the team's builders only. Once Creator is signed in on your laptop (the
 * checklist says so), that comes first and the steps fold away, so the page never says "Done"
 * and "the installer isn't ready" at once (audit T-07).
 */
function InstallClaude({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  const release = useCreatorRelease()
  const readiness = useReadiness(teamId, team !== undefined && team.status !== 'withdrawn')
  if (!team) return null

  const signedIn = readiness.data?.items.find((i) => i.key === 'creator')?.reason === 'signed_in'

  if (eventHasEnded(team)) {
    // After the event: no installer, no "switch it on before the event" (#28).
    return (
      <p className="text-muted-foreground">
        The event has ended, so Creator can't reach Claude for your team any more. Your code is safe
        in your team's repository and on your laptop.
      </p>
    )
  }

  if (release.isPending) return <SectionSkeleton label="Loading the installer…" lines={3} />
  const info = release.isError ? undefined : release.data
  const available = info?.available === true

  if (signedIn) {
    return (
      <div className="grid gap-4">
        <Alert variant="success" icon title="Creator is signed in to your team on your laptop.">
          <p className="col-start-2 text-muted-foreground">
            Type <code className="font-mono">creator whoami</code> in your terminal to check which
            team it uses.
          </p>
        </Alert>
        {info && available && (
          <details className="group rounded-lg border bg-card">
            <summary
              className={cn(
                'flex min-h-11 cursor-pointer list-none items-center gap-2 rounded-lg px-4 font-medium',
                focusRing,
              )}
            >
              <ChevronRightIcon
                aria-hidden="true"
                className="size-4 transition-transform group-open:rotate-90"
              />
              Install it on another computer
            </summary>
            <div className="border-t p-4">
              <Installer release={info} />
            </div>
          </details>
        )}
      </div>
    )
  }

  if (!info || !available) {
    return (
      <Alert variant="info" icon title="The installer isn't ready on this server yet.">
        <p className="col-start-2 text-muted-foreground">
          Your organisers will switch it on before the event; check back here then.
        </p>
      </Alert>
    )
  }

  return (
    <div className="grid gap-4">
      <p className="text-[0.9375rem] leading-6">
        Creator sets up Claude Code on your computer and connects it to your team, so it uses the
        team's AI access. It runs Claude Code; you don't need an Anthropic account.
      </p>
      {team.status !== 'approved' && (
        <p className="text-muted-foreground">
          You can install it now. Signing in works once your team is approved.
        </p>
      )}
      <Installer release={info} />
    </div>
  )
}

function Installer({ release }: { release: CreatorRelease }) {
  const [os, setOs] = useState<Os>(() => guessOs(navigator.userAgent))
  return (
    <Tabs
      variant="segmented"
      value={os}
      onValueChange={(value) => {
        const next = OSES.find((o) => o.id === value)
        if (next) setOs(next.id)
      }}
    >
      <TabsList aria-label="Your computer">
        {OSES.map((o) => (
          <TabsTrigger key={o.id} value={o.id} className="max-sm:h-10">
            {o.label}
          </TabsTrigger>
        ))}
      </TabsList>
      {OSES.map((o) => (
        <TabsContent key={o.id} value={o.id}>
          <Steps os={o.id} release={release} />
        </TabsContent>
      ))}
    </Tabs>
  )
}

function Steps({ os, release }: { os: Os; release: CreatorRelease }) {
  const command = (os === 'windows' ? release.windows_command : release.unix_command) ?? ''
  return (
    // Each step keeps `display: list-item` (its content goes in a div), so every step keeps its
    // number: a grid <li> loses its marker and the count skips it (#27).
    <ol className="grid list-decimal gap-4 pl-5 marker:text-muted-foreground">
      <li>{OPEN_TERMINAL[os]}</li>
      <li>
        <div className="grid gap-2">
          <p>Paste this command and press Enter:</p>
          <CodeBlock
            code={command}
            label={`Install command for ${os === 'macos' ? 'macOS' : os === 'windows' ? 'Windows' : 'Linux'}`}
            title={os === 'windows' ? 'PowerShell' : 'Terminal'}
            copyLabel="Copy the command"
            copiedMessage="Copied. Paste it into the window you opened, then press Enter."
          />
          <p className="text-sm text-muted-foreground">
            It downloads Creator, checks it hasn't been changed (its checksum and PathCreators'
            signature), installs it and tells you what it changed.
          </p>
        </div>
      </li>
      <li>
        Your browser opens a PathCreators page with a code. Check it matches the code in the window,
        tick that you started it, and press Approve.
      </li>
      <li>
        <div className="grid gap-2">
          <p>Check it worked: it shows your team.</p>
          <CodeBlock
            code="creator whoami"
            label="Check which team Creator uses"
            title="Terminal"
            copyLabel="Copy creator whoami"
            prompt
          />
        </div>
      </li>
    </ol>
  )
}

export const section: TeamPageSection = {
  id: 'install-claude',
  title: 'Creator on your laptop',
  linkLabel: 'Go to Creator on your laptop',
  order: 10,
  tab: 'build',
  Component: InstallClaude,
  visible: (team) => team.status !== 'withdrawn' && isBuilder(team),
}
