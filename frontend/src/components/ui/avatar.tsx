import { Avatar as AvatarPrimitive } from 'radix-ui'
import type { ComponentProps } from 'react'

import { cn } from '../cn'
import { initials } from './initials'

const sizes = {
  xs: 'size-6 text-[0.625rem]',
  sm: 'size-8 text-xs',
  default: 'size-9 text-sm',
  lg: 'size-12 text-base',
} as const

export type AvatarSize = keyof typeof sizes

export interface AvatarProps extends Omit<ComponentProps<typeof AvatarPrimitive.Root>, 'children'> {
  /** The person's name: the initials fallback and the image's alt text. */
  name: string
  /** A photo; while it loads, or if it fails, the initials show instead. */
  src?: string | null
  size?: AvatarSize
  /**
   * `true` (default) when a name is shown next to it: the avatar is then decorative and hidden
   * from screen readers. Set `false` for an avatar on its own, so it is read as the name.
   */
  decorative?: boolean
}

/** A round photo or initials on a quiet tile. */
export function Avatar({
  name,
  src,
  size = 'default',
  decorative = true,
  className,
  ...props
}: AvatarProps) {
  return (
    <AvatarPrimitive.Root
      data-slot="avatar"
      className={cn(
        'relative inline-flex shrink-0 overflow-hidden rounded-full bg-muted align-middle ring-1 ring-border select-none',
        sizes[size],
        className,
      )}
      {...(decorative ? { 'aria-hidden': true } : { role: 'img', 'aria-label': name })}
      {...props}
    >
      {src && (
        <AvatarPrimitive.Image src={src} alt="" className="aspect-square size-full object-cover" />
      )}
      {/* Initials as generated content: shown, but not text, so a button holding an avatar is
          named by its label alone (WCAG 2.5.3 label in name). */}
      <AvatarPrimitive.Fallback
        data-slot="avatar-fallback"
        data-initials={initials(name)}
        delayMs={src ? 400 : undefined}
        className="flex size-full items-center justify-center font-medium text-foreground before:content-[attr(data-initials)]"
      />
    </AvatarPrimitive.Root>
  )
}

/**
 * Overlapping avatars with a "+N" for the rest. The group is one image named after everyone
 * ("Rana Khoury, Maya Haddad and 3 more"), so a screen reader hears the names once.
 */
export function AvatarGroup({
  people,
  max = 4,
  size = 'sm',
  label,
  className,
}: {
  people: { name: string; src?: string | null }[]
  /** How many avatars to draw before "+N". */
  max?: number
  size?: AvatarSize
  /** The accessible name; default: the names, then "and N more". */
  label?: string
  className?: string
}) {
  const shown = people.slice(0, max)
  const rest = people.length - shown.length
  const names = shown.map((p) => p.name).join(', ')
  const name = label ?? (rest > 0 ? `${names} and ${String(rest)} more` : names)
  return (
    <div
      data-slot="avatar-group"
      role="img"
      aria-label={name}
      className={cn('flex items-center -space-x-2', className)}
    >
      {shown.map((person, i) => (
        <Avatar
          // Names can repeat; the index keeps keys unique.
          key={`${person.name}-${String(i)}`}
          name={person.name}
          src={person.src}
          size={size}
          className="ring-2 ring-background"
        />
      ))}
      {rest > 0 && (
        <span
          aria-hidden="true"
          className={cn(
            'relative inline-flex shrink-0 items-center justify-center rounded-full bg-secondary font-medium text-secondary-foreground ring-2 ring-background',
            sizes[size],
          )}
        >
          +{rest}
        </span>
      )}
    </div>
  )
}
