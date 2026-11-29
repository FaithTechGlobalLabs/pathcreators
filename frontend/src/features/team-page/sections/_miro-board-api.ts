import { useQuery, type QueryClient } from '@tanstack/react-query'

import type { Schemas } from '../../../api/client'
import { ApiError, sendJson } from '../../../app/auth/session'

/** The team's Miro board as the API tells its members (E08.S1, BRN-01): status and links. */
export type TeamBoard = Schemas['TeamBoardOut']

/** How often the section looks again while the board is being made. */
export const BOARD_POLL_MS = 5_000

export function boardQueryKey(teamId: string) {
  return ['team-boards', teamId] as const
}

async function getBoard(teamId: string): Promise<TeamBoard> {
  const response = await fetch(`/api/team-boards/${encodeURIComponent(teamId)}`, {
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) {
    let code = `http_${String(response.status)}`
    let message = `Request failed with status ${String(response.status)}`
    try {
      const body = (await response.json()) as { detail?: { code?: string; message?: string } }
      code = body.detail?.code ?? code
      message = body.detail?.message ?? message
    } catch {
      // Not JSON: keep the status.
    }
    throw new ApiError(response.status, code, message, {})
  }
  return (await response.json()) as TeamBoard
}

export function useTeamBoard(teamId: string, enabled: boolean) {
  return useQuery({
    queryKey: boardQueryKey(teamId),
    queryFn: () => getBoard(teamId),
    enabled: enabled && teamId !== '',
    refetchInterval: (query) => (query.state.data?.status === 'preparing' ? BOARD_POLL_MS : false),
    retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 1,
  })
}

/**
 * The leader asks for a new board link: the board is copied (work included) and the old link
 * stops working, for when someone who had it shouldn't edit any more (ADR-007).
 */
export async function replaceBoard(client: QueryClient, teamId: string): Promise<TeamBoard> {
  const board = await sendJson<TeamBoard>(
    client,
    'POST',
    `/api/team-boards/${encodeURIComponent(teamId)}/replace`,
    undefined,
    { updateSession: false },
  )
  client.setQueryData(boardQueryKey(teamId), board)
  return board
}

/**
 * Only ever frame or link to Miro itself: `https://miro.com/...`. The API promises this too
 * (and the database checks it); this is the last line before an iframe `src` and an `href`.
 */
export function miroUrl(value: string | null | undefined): string | null {
  if (!value) return null
  try {
    const url = new URL(value)
    return url.protocol === 'https:' && url.hostname === 'miro.com' ? url.href : null
  } catch {
    return null
  }
}

/**
 * The iframe's sandbox. Miro's board app needs its scripts and its own origin (its storage keeps
 * an anonymous editor's session, A-6), forms, and popups for its menus and help links, which
 * must not inherit the sandbox. `allow-storage-access-by-user-activation` lets Miro ask for its
 * cookies where the browser blocks third-party storage (Safari; ADR-007 open question). Not
 * allowed: top navigation, so the board can never send the team page somewhere else. Scripts
 * plus same-origin is safe here because Miro is a different origin from PathCreators.
 */
export const MIRO_SANDBOX = [
  'allow-scripts',
  'allow-same-origin',
  'allow-forms',
  'allow-popups',
  'allow-popups-to-escape-sandbox',
  'allow-storage-access-by-user-activation',
].join(' ')

/** What Miro's own embed code allows (Live Embed): full screen and the clipboard. */
export const MIRO_ALLOW = 'fullscreen; clipboard-read; clipboard-write'
