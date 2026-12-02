import { clsx, type ClassValue } from 'clsx'
import { extendTailwindMerge } from 'tailwind-merge'

/**
 * The theme names tailwind-merge can't guess (docs/brand/tokens.json): without them it reads
 * `text-caption` as a colour and drops `text-muted-foreground` next to it. cn.test.ts checks
 * these lists against tokens.json.
 */
export const MERGE_THEME = {
  text: [
    'display',
    'h1',
    'h1-compact',
    'h2',
    'h3',
    'h4',
    'body',
    'small',
    'label',
    'caption',
    'mono',
  ],
  shadow: ['e0', 'e1', 'e2', 'e3'],
  spacing: ['inline', 'stack', 'field', 'card-dense', 'card', 'section'],
  container: ['page', 'content', 'narrow'],
}

const twMerge = extendTailwindMerge({ extend: { theme: MERGE_THEME } })

/** Join class names and let later Tailwind classes win over earlier ones (shadcn/ui's `cn`). */
export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}
