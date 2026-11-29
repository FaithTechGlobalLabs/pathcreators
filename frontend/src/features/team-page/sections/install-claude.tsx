import { useId, useState, type KeyboardEvent } from 'react'

import { Button } from '../../../components/ui/button'
import { cn } from '../../../components/cn'
import { focusRing } from '../../../components/ui/styles'
import { useCreatorRelease, type CreatorRelease } from '../../device/api'
import { guessOs, type Os } from '../../device/os'
import { useTeam, type Team } from '../../teams/api'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'

const TABS: { id: Os; label: string }[] = [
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
 * "Install / connect Claude Code" (TBX-02, INS-01): the one-line installer per OS, and what
 * happens next. Shown to the team's builders only.
 */
function InstallClaude({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  const release = useCreatorRelease()
  const [os, setOs] = useState<Os>(() => guessOs(navigator.userAgent))
  const baseId = useId()
  if (!team) return null

  if (release.isPending) {
    return (
      <p role="status" className="text-muted-foreground">
        Loading the installer…
      </p>
    )
  }
  if (release.isError || !release.data.available) {
    return (
      <p>
        The installer isn't ready on this server yet. Your organizers will switch it on before the
        event; check back here then.
      </p>
    )
  }

  const onKey = (event: KeyboardEvent<HTMLButtonElement>) => {
    const index = TABS.findIndex((t) => t.id === os)
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key]
    if (step === undefined) return
    event.preventDefault()
    const next = TABS[(index + step + TABS.length) % TABS.length]
    if (!next) return
    setOs(next.id)
    document.getElementById(`${baseId}-tab-${next.id}`)?.focus()
  }

  return (
    <div className="max-w-2xl space-y-4">
      <p>
        Creator sets up Claude Code on your computer and connects it to your team, so it uses the
        team's AI access. It runs Claude Code; you don't need an Anthropic account.
      </p>
      {team.status !== 'approved' && (
        <p className="text-muted-foreground">
          You can install it now. Signing in works once your team is approved.
        </p>
      )}
      <div role="tablist" aria-label="Your computer" className="flex gap-2">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            id={`${baseId}-tab-${t.id}`}
            aria-selected={os === t.id}
            aria-controls={`${baseId}-panel`}
            tabIndex={os === t.id ? 0 : -1}
            onClick={() => {
              setOs(t.id)
            }}
            onKeyDown={onKey}
            className={cn(
              'rounded-md border px-3 py-1.5 text-sm',
              os === t.id
                ? 'border-transparent bg-accent text-accent-foreground'
                : 'border-input bg-background text-foreground',
              focusRing,
            )}
          >
            {t.label}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        id={`${baseId}-panel`}
        aria-labelledby={`${baseId}-tab-${os}`}
        className="space-y-4"
      >
        <Steps os={os} release={release.data} />
      </div>
    </div>
  )
}

function Steps({ os, release }: { os: Os; release: CreatorRelease }) {
  const command = (os === 'windows' ? release.windows_command : release.unix_command) ?? ''
  const [copied, setCopied] = useState<string | null>(null)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(command)
      setCopied('Copied. Paste it into the window you opened, then press Enter.')
    } catch {
      setCopied('We couldn’t copy it for you. Select the command above and copy it yourself.')
    }
  }
  return (
    <ol className="list-decimal space-y-3 pl-5">
      <li>{OPEN_TERMINAL[os]}</li>
      <li className="space-y-2">
        <p>Paste this command and press Enter:</p>
        <pre className="overflow-x-auto rounded-md border bg-muted p-3 font-mono text-sm whitespace-pre-wrap break-all">
          <code>{command}</code>
        </pre>
        <Button variant="outline" size="sm" onClick={() => void copy()}>
          Copy the command
        </Button>
        {copied && (
          <p role="status" className="text-sm text-muted-foreground">
            {copied}
          </p>
        )}
        <p className="text-sm text-muted-foreground">
          It downloads Creator, checks it hasn't been changed (its checksum and PathCreators'
          signature), installs it and tells you what it changed.
        </p>
      </li>
      <li>
        Your browser opens a PathCreators page with a code. Check it matches the code in the window,
        tick that you started it, and press Approve.
      </li>
      <li>
        Type <code className="font-mono">creator whoami</code>: it shows your team. You're ready.
      </li>
    </ol>
  )
}

export const section: TeamPageSection = {
  id: 'install-claude',
  title: 'Install / connect Claude Code',
  linkLabel: 'Go to Install Creator',
  order: 10,
  group: 'build',
  Component: InstallClaude,
  visible: (team) => team.status !== 'withdrawn' && isBuilder(team),
}
