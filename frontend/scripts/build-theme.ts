/**
 * Regenerate the frontend theme from docs/brand/tokens.json (see src/theme/generate.ts).
 *
 *   pnpm theme          write src/theme/tokens.css, src/theme/theme.css, public/favicon.svg
 *   pnpm theme:check    exit 1 if any of them is stale (also checked by the Vitest suite)
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

import { generateTheme } from '../src/theme/generate.ts'

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const brand = resolve(frontend, '../docs/brand')
const check = process.argv.includes('--check')

const outputs = generateTheme(
  JSON.parse(readFileSync(resolve(brand, 'tokens.json'), 'utf8')),
  readFileSync(resolve(brand, 'tokens.css'), 'utf8'),
)

const stale: string[] = []
for (const [file, content] of Object.entries(outputs)) {
  const path = resolve(frontend, file)
  let current: string | undefined
  try {
    current = readFileSync(path, 'utf8')
  } catch {
    current = undefined
  }
  if (current === content) continue
  if (check) stale.push(file)
  else {
    writeFileSync(path, content)
    console.log(`wrote frontend/${file}`)
  }
}

if (check && stale.length > 0) {
  console.error(`Theme files are stale: ${stale.join(', ')}. Run: pnpm theme`)
  process.exit(1)
}
if (check) console.log('Theme files match docs/brand/tokens.json.')
