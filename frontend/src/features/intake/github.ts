/** `@maya-builds`, `github.com/maya-builds` and `https://github.com/maya-builds` all mean `maya-builds`. */
export function cleanUsername(typed: string): string {
  return typed
    .trim()
    .replace(/^@/, '')
    .replace(/^(?:https?:\/\/)?(?:www\.)?github\.com\//i, '')
    .replace(/\/+$/, '')
}
