import { z } from 'zod'

import rawCredits from './credits.json'
import rawStats from './build-stats.json'

/**
 * The numbers behind the "How this was built" page. `build-stats.json` is written by
 * `just build-stats` (scripts/build_stats.py, where the counting rules are); `credits.json` is
 * edited by hand and never generated. Both are bundled at build time: no API calls.
 */
export interface LanguageLines {
  name: string
  product: number
  test: number
}

export interface TestSuite {
  id: string
  name: string
  tool: string
  count: number
}

export interface BuildStats {
  generated_at: string
  commit: string
  code: {
    languages: LanguageLines[]
    product_lines: number
    test_lines: number
    total_lines: number
  }
  tests: { suites: TestSuite[]; total: number; test_files: number }
  effort: {
    estimate_days: number
    estimate_hours: number
    planned_weeks: number
    planned_calendar_days: number
    first_commit_at: string
    last_commit_at: string
    elapsed_hours: number
    elapsed_days: number
    /** Planned calendar days / elapsed days, rounded down; null when there is no honest claim. */
    calendar_speedup: number | null
  }
  delivery: {
    commits: number
    stories_delivered: number
    stories_total: number
    epics_delivered: number
    epics_total: number
    languages_used: number
    security_findings_fixed: number
  }
}

const line = (max: number) =>
  z
    .string()
    .max(max)
    .refine((text) => !/[\r\n]/.test(text), 'one line only')

/**
 * One contribution to PathCreators. `hours` is shown only when someone has filled it in: it is
 * never estimated, and zero is not allowed (leave it null). `hours_from_stats` marks the AI
 * agents' entry: their time is the plan-against-the-clock section, so the card links there.
 */
export const creditSchema = z
  .object({
    who: line(80),
    role: line(60).min(1),
    contribution: line(240).min(1),
    hours: z.number().positive().nullable(),
    link: z
      .url({ protocol: /^https$/ })
      .nullable()
      .optional(),
    hours_from_stats: z.boolean().optional(),
  })
  .strict()

export const creditsSchema = z.array(creditSchema)

export type Credit = z.infer<typeof creditSchema>

export const buildStats: BuildStats = rawStats
export const credits: Credit[] = creditsSchema.parse(rawCredits)

/** Hours people have entered for their own work (the agents' entry links to the chart). */
export function humanHours(list: readonly Credit[]): number | null {
  const total = list
    .filter((credit) => !credit.hours_from_stats)
    .reduce((sum, credit) => sum + (credit.hours ?? 0), 0)
  return total > 0 ? total : null
}

const integer = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 })
const oneDecimal = new Intl.NumberFormat('en-US', { maximumFractionDigits: 1 })

export function formatCount(value: number): string {
  return integer.format(value)
}

/** The calendar speed-up, as on the page: "≈60×". */
export function formatSpeedup(value: number): string {
  return `≈${integer.format(value)}×`
}

export function formatDecimal(value: number): string {
  return oneDecimal.format(value)
}

export function plural(value: number, one: string, many: string): string {
  return value === 1 ? one : many
}

export function formatDays(value: number): string {
  return `${oneDecimal.format(value)} ${plural(value, 'day', 'days')}`
}

export function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString('en-US', { dateStyle: 'long', timeZone: 'UTC' })
}
