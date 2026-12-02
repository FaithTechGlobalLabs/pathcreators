/** `@maya`, `github.com/maya` and `https://github.com/maya` all mean `maya`. */
export function cleanUsername(typed: string): string {
  return typed
    .trim()
    .replace(/^@/, '')
    .replace(/^(?:https?:\/\/)?(?:www\.)?github\.com\//i, '')
    .replace(/\/+$/, '')
}
