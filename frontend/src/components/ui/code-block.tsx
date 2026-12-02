import type { ReactNode } from 'react'

import { cn } from '../cn'
import { CopyButton } from './copy-button'

/**
 * A command or a few lines of code, in monospace on a quiet fill, with a copy button. Long lines
 * scroll inside the block (the block is a focusable, named region so keyboard users can scroll).
 */
export function CodeBlock({
  code,
  label,
  title,
  copyLabel = 'Copy code',
  copiedMessage = 'Copied to clipboard',
  prompt = false,
  className,
}: {
  code: string
  /** Names the scrolling region for screen readers ("Install command"). */
  label: string
  /** A small caption in the header bar ("Terminal", a file name). */
  title?: ReactNode
  copyLabel?: string
  copiedMessage?: ReactNode
  /** Show a `$` before each line (not copied). */
  prompt?: boolean
  className?: string
}) {
  const lines = code.replace(/\n$/, '').split('\n')
  return (
    <div
      data-slot="code-block"
      className={cn('overflow-hidden rounded-lg border bg-subtle text-foreground', className)}
    >
      <div className="flex items-center justify-between gap-2 border-b py-1 pr-1 pl-3">
        <span className="truncate text-xs font-medium text-muted-foreground">{title ?? label}</span>
        <CopyButton value={code} label={copyLabel} copiedMessage={copiedMessage} />
      </div>
      <pre
        role="region"
        aria-label={label}
        tabIndex={0}
        className="overflow-x-auto px-3 py-3 font-mono text-[0.8125rem] leading-5 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
      >
        <code>
          {lines.map((line, i) => (
            <span key={i} className="block">
              {prompt && (
                <span aria-hidden="true" className="mr-2 text-muted-foreground select-none">
                  $
                </span>
              )}
              {line || ' '}
            </span>
          ))}
        </code>
      </pre>
    </div>
  )
}
