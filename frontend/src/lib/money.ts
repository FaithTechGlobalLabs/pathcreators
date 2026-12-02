/**
 * Money in the UI, in whole cents (#35). The API sends dollars as numbers with more decimals
 * than cents (a budget left after fixed costs, say 40.99432); every screen turns them into cents
 * the same way, here, and formats them once:
 *
 * - what was spent or will cost rounds UP, so a cost never reads lower than it is;
 * - what may be spent (a budget, its maximum, a cap) rounds DOWN, so it never reads higher than
 *   it is, and the amount shown can always be saved.
 */

/** Float noise first (40.99 * 100 is 4098.999…), then up or down to the cent. */
function cents(dollars: number, round: (n: number) => number): number {
  return round(Math.round(dollars * 10_000) / 100)
}

/** Whole cents of something spent or charged (rounded up). */
export function costCents(dollars: number): number {
  return cents(dollars, Math.ceil)
}

/** Whole cents of something that may be spent: a budget, a maximum, a cap (rounded down). */
export function allowanceCents(dollars: number): number {
  return cents(dollars, Math.floor)
}

/** Whole cents of an amount someone typed, or NaN. */
export function typedCents(text: string): number {
  const value = Number(text.trim())
  return text.trim() === '' || !Number.isFinite(value) ? Number.NaN : cents(value, Math.round)
}

const formatter = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})
const whole = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  maximumFractionDigits: 0,
})

/** `$1,234.56`; `$1,235` with `{ whole: true }` (a big total, rounded). */
export function formatCents(amount: number, { whole: round = false } = {}): string {
  return round ? whole.format(amount / 100) : formatter.format(amount / 100)
}

/** `$4.81`: a cost, rounded up to the cent. */
export function formatCost(dollars: number): string {
  return formatCents(costCents(dollars))
}

/** `$40.99`: a budget or a limit, rounded down to the cent. */
export function formatAllowance(dollars: number): string {
  return formatCents(allowanceCents(dollars))
}

/** `40.99`: cents for a number input (no float tails like 40.99432). */
export function centsInput(amount: number): string {
  return (amount / 100).toFixed(2)
}
