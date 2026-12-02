import { execFileSync } from 'node:child_process'
import { existsSync, statSync } from 'node:fs'
import type { IncomingMessage, ServerResponse } from 'node:http'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

import type { Connect, Plugin, ResolvedConfig } from 'vite'

/** Where the user guide is served: `/guide/` in every environment (frontend/docker/nginx.conf). */
export const GUIDE_BASE = '/guide/'

const repoRoot = fileURLToPath(new URL('../..', import.meta.url))
const guideSources = path.join(repoRoot, 'docs', 'guide')
const builder = path.join(guideSources, 'tools', 'build_site.py')

/**
 * The user guide (docs/guide/, Markdown) inside the web app, at /guide/.
 *
 * - `vite` and `vite build` build it into `public/guide/` (git-ignored) with
 *   docs/guide/tools/build_site.py, so the dev server serves it and the build copies it into
 *   `dist/guide/`. The dev server rebuilds it when a guide page changes.
 * - The web image builds it in its own stage instead (`PC_GUIDE_PREBUILT=1`, frontend/Dockerfile).
 * - `/guide/` and its folders open their `index.html`, and a guide page that doesn't exist is a
 *   real 404, never the app's index.html (as nginx does).
 */
export function guidePlugin(): Plugin {
  let config: ResolvedConfig
  let out = ''

  const build = (): void => {
    const python = process.env.PYTHON ?? 'python3'
    const log = execFileSync(python, [builder, '--out', out], { encoding: 'utf8', stdio: 'pipe' })
    config.logger.info(`guide: ${log.trim()}`, { timestamp: true })
  }

  return {
    name: 'pathcreators-guide',
    configResolved(resolved) {
      config = resolved
      out = path.join(resolved.publicDir, 'guide')
      const skip =
        Boolean(process.env.VITEST) || process.env.PC_GUIDE_PREBUILT === '1' || !existsSync(builder)
      if (skip) return
      if (resolved.command === 'build') {
        build()
        return
      }
      try {
        build()
      } catch (error) {
        // The app still runs without the guide; say why it is missing.
        resolved.logger.warn(`guide: not built (${String(error)}); /guide/ will be missing`)
      }
    },
    configureServer(server) {
      if (existsSync(builder) && !process.env.VITEST) {
        server.watcher.add(guideSources)
        let timer: ReturnType<typeof setTimeout> | undefined
        server.watcher.on('all', (_event, file) => {
          if (!file.startsWith(guideSources + path.sep) || file.includes(`${path.sep}_site`)) return
          clearTimeout(timer)
          timer = setTimeout(() => {
            try {
              build()
            } catch (error) {
              config.logger.warn(`guide: rebuild failed (${String(error)})`)
            }
          }, 200)
        })
      }
      server.middlewares.use(guideMiddleware(() => out))
    },
    configurePreviewServer(server) {
      server.middlewares.use(
        guideMiddleware(() => path.resolve(config.root, config.build.outDir, 'guide')),
      )
    },
  }
}

/** `/guide` → `/guide/`; folders → their index.html; a missing guide file → 404. */
export function guideMiddleware(dir: () => string): Connect.NextHandleFunction {
  return (req: IncomingMessage, res: ServerResponse, next: Connect.NextFunction) => {
    const url = req.url ?? '/'
    const [pathname = '/', query] = url.split('?', 2)
    if (pathname === GUIDE_BASE.slice(0, -1)) {
      res.statusCode = 301
      res.setHeader('Location', GUIDE_BASE + (query ? `?${query}` : ''))
      res.end()
      return
    }
    if (!pathname.startsWith(GUIDE_BASE)) {
      next()
      return
    }
    let rel: string
    try {
      rel = decodeURIComponent(pathname.slice(GUIDE_BASE.length))
    } catch {
      rel = '\0'
    }
    if (rel === '' || rel.endsWith('/')) rel += 'index.html'
    const root = path.resolve(dir())
    const file = path.resolve(root, rel)
    const inside = file.startsWith(root + path.sep)
    if (inside && existsSync(file) && statSync(file).isDirectory()) {
      res.statusCode = 301
      res.setHeader('Location', `${pathname}/`)
      res.end()
      return
    }
    if (!inside || !existsSync(file)) {
      res.statusCode = 404
      res.setHeader('Content-Type', 'text/plain; charset=utf-8')
      res.end('This page of the guide does not exist. Open /guide/ for the start.\n')
      return
    }
    req.url = GUIDE_BASE + rel.split(path.sep).map(encodeURIComponent).join('/')
    next()
  }
}
