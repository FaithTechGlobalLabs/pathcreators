/**
 * Shared logic for the file-based registries (console panels, team-page sections, nav items).
 *
 * Each registry globs a folder with `import.meta.glob` and reads one named export from each
 * file. Rules, the same everywhere:
 *
 * - Files whose name starts with `_` are helpers (`_shared.tsx`) and are skipped.
 * - A file that does not export the expected name is skipped, with a console warning in
 *   development, so one unfinished file never takes the whole app down.
 * - Two entries with the same `id` are a programming error and throw.
 * - Entries are sorted by `order`, then `id`.
 */

export interface RegistryEntry {
  id: string
  order: number
}

type Modules = Record<string, object | undefined>

function baseName(file: string): string {
  return file.slice(file.lastIndexOf('/') + 1)
}

export function isHelperFile(file: string): boolean {
  return baseName(file).startsWith('_')
}

export interface CollectOptions {
  /** Called for a skipped file. Defaults to `console.warn` in development, silent in production. */
  warn?: (message: string) => void
}

const defaultWarn = (message: string) => {
  if (import.meta.env.DEV) console.warn(message)
}

/**
 * Read `exportName` from every module (one entry, or an array of entries), skip helpers and
 * files without it, reject duplicate ids, and sort by `order` then `id`.
 */
export function collectEntries<T extends RegistryEntry>(
  modules: Modules,
  exportName: string,
  kind: string,
  { warn = defaultWarn }: CollectOptions = {},
): T[] {
  const entries: T[] = []
  const owners = new Map<string, string>()
  for (const file of Object.keys(modules).sort()) {
    if (isHelperFile(file)) continue
    const mod = modules[file] as Record<string, unknown> | undefined
    const value = mod?.[exportName] as T | T[] | undefined
    if (value === undefined) {
      warn(
        `[registry] ${file} does not export \`${exportName}\`, so no ${kind} was added. ` +
          `Export one, or prefix helper files with "_".`,
      )
      continue
    }
    for (const entry of Array.isArray(value) ? value : [value]) {
      const owner = owners.get(entry.id)
      if (owner) throw new Error(`${kind} id "${entry.id}" is used by ${owner} and ${file}`)
      owners.set(entry.id, file)
      entries.push(entry)
    }
  }
  return entries.sort((a, b) => a.order - b.order || a.id.localeCompare(b.id))
}
