/**
 * ONE status vocabulary (#23): the words for an app's deploy state, a team's AI budget and an
 * event's phase, the same on home, the team page and the console. Use these instead of writing
 * the words again; a screen may add detail after them ("Live · AI closes 17:21").
 */

/** A team's app: never deployed, a deploy running, live, or the last deploy failed. */
export const DEPLOY_STATUS = {
  never_deployed: 'Not deployed yet',
  deploying: 'Deploying',
  live: 'Live',
  failed: 'Failed',
} as const

export type DeployStatusKey = keyof typeof DEPLOY_STATUS

/** A team's AI budget, by the API's `status` (`ok`, `near_limit`, `reached`). */
export const AI_BUDGET_STATUS = {
  ok: 'OK',
  near_limit: 'Getting close',
  reached: 'Limit reached',
} as const

export type AIBudgetStatusKey = keyof typeof AI_BUDGET_STATUS

/** The words a budget meter says at its warn and danger thresholds. */
export const AI_BUDGET_METER_TEXT = {
  warn: AI_BUDGET_STATUS.near_limit,
  danger: AI_BUDGET_STATUS.reached,
} as const

/** An event: not started, on, or over. */
export const EVENT_PHASE = {
  upcoming: 'Upcoming',
  live: 'Live',
  ended: 'Ended',
} as const

export type EventPhaseKey = keyof typeof EVENT_PHASE
