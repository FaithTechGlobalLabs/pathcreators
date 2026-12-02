import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { applyRouteGuards } from '../../../app/auth/guards'
import { callTo, signedIn, stubApi } from '../../../app/auth/testing'
import { axePage } from '../../../test/axe'
import type { Team } from '../../teams/api'
import { makeInvites, memberView } from '../../teams/testing'
import { routes } from '../routes'
import type { InspirationResults, InspirationStatus } from './_inspiration-api'
import { mobbinUrl } from './_inspiration-api'

afterEach(() => {
  vi.unstubAllGlobals()
})

const STATUS = '/api/inspiration/teams/team-1'
const SEARCH = '/api/inspiration/teams/team-1/search'

function status(overrides: Partial<InspirationStatus> = {}): InspirationStatus {
  return {
    team_id: 'team-1',
    state: 'ready',
    message: null,
    searches_used: 1,
    searches_limit: 20,
    searches_left: 19,
    ...overrides,
  }
}

function results(overrides: Partial<InspirationResults> = {}): InspirationResults {
  return {
    team_id: 'team-1',
    query: 'donation flow',
    kind: 'flow',
    platform: 'web',
    searches_used: 2,
    searches_limit: 20,
    searches_left: 18,
    results: [
      {
        id: 'f-1',
        title: 'Donation Flow flow 1',
        app: 'Kindred',
        platform: 'web',
        image_url: 'https://cdn.mobbin.com/f-1.png',
        link: 'https://mobbin.com/flows/f-1',
        screens: 4,
      },
      {
        id: 'f-2',
        title: 'Donation Flow flow 2',
        app: 'Harvest',
        platform: 'web',
        image_url: null,
        link: 'javascript:alert(1)',
        screens: null,
      },
    ],
    ...overrides,
  }
}

function renderTeam(team: Team, routesFor: NonNullable<Parameters<typeof stubApi>[1]>) {
  const mock = stubApi(signedIn({ id: team.my_user_id }), {
    'GET /api/teams/team-1': () => ({ body: team }),
    'GET /api/teams/team-1/invites': () => ({ body: makeInvites() }),
    ...routesFor,
  })
  const router = createMemoryRouter(applyRouteGuards(routes, []), {
    initialEntries: ['/teams/team-1?tab=ideas'],
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <main>
        <RouterProvider router={router} />
      </main>
    </QueryClientProvider>,
  )
  return { ...view, mock, client }
}

async function inspirationSection() {
  const heading = await screen.findByRole('heading', { name: 'Design inspiration' })
  const section = heading.closest('section')
  if (!section) throw new Error('no section')
  return within(section)
}

const approved = memberView({ status: 'approved', decided_at: '2030-01-05T10:00:00Z' })

describe('Design inspiration section (E10.S3, DES-06)', () => {
  it('searches "donation flow" and shows Mobbin results with credit', async () => {
    let reads = 0
    const { container, mock } = renderTeam(approved, {
      [`GET ${STATUS}`]: () => {
        reads += 1
        return { body: status(reads > 1 ? { searches_used: 2, searches_left: 18 } : {}) }
      },
      [`POST ${SEARCH}`]: () => ({ body: results() }),
    })
    const section = await inspirationSection()
    expect(
      await section.findByText(/19 of 20 design searches left for your team/),
    ).toBeInTheDocument()
    expect(await axePage(container)).toHaveNoViolations()

    const user = userEvent.setup()
    await user.type(section.getByLabelText('What are you designing?'), 'donation flow')
    await user.click(section.getByLabelText('Flows (several steps)'))
    await user.click(section.getByRole('button', { name: 'Search' }))

    const list = await section.findByRole('list', { name: 'Mobbin flows for “donation flow”' })
    expect(within(list).getAllByRole('listitem')).toHaveLength(2)
    const image = within(list).getByRole('img', { name: 'Donation Flow flow 1, from Kindred' })
    expect(image).toHaveAttribute('src', 'https://cdn.mobbin.com/f-1.png')
    expect(image).toHaveAttribute('referrerpolicy', 'no-referrer')
    expect(within(list).getByText('Kindred · 4 screens')).toBeInTheDocument()
    expect(within(list).getByText('No preview')).toBeInTheDocument()
    const links = within(list).getAllByRole('link')
    expect(links).toHaveLength(1)
    expect(links[0]).toHaveAttribute('href', 'https://mobbin.com/flows/f-1')
    expect(links[0]).toHaveAttribute('rel', 'noopener noreferrer')
    expect(section.getByRole('link', { name: /^Mobbin/ })).toHaveAttribute(
      'href',
      'https://mobbin.com',
    )
    expect(section.getByText(/don’t copy these images into your app/)).toBeInTheDocument()
    expect(
      await section.findByText(/18 of 20 design searches left for your team/),
    ).toBeInTheDocument()

    const sent = callTo(mock, SEARCH)
    expect(sent.body).toEqual({ query: 'donation flow', kind: 'flow', platform: 'web' })
    expect(sent.headers.get('X-CSRF-Token')).toBeTruthy()
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('says when nothing matched', async () => {
    renderTeam(approved, {
      [`GET ${STATUS}`]: () => ({ body: status() }),
      [`POST ${SEARCH}`]: () => ({ body: results({ query: 'zzz qq', results: [] }) }),
    })
    const section = await inspirationSection()
    const user = userEvent.setup()
    await user.type(await section.findByLabelText('What are you designing?'), 'zzz qq')
    await user.click(section.getByRole('button', { name: 'Search' }))
    expect(await section.findByText('Nothing matched “zzz qq”')).toBeInTheDocument()
  })

  it('shows the quota message when the last search is used, and stops offering search', async () => {
    let refused = false
    const { container } = renderTeam(approved, {
      [`GET ${STATUS}`]: () => ({
        body: refused
          ? status({
              state: 'quota_reached',
              message: 'Design quota reached. Your team has used all 20 of its design searches.',
              searches_used: 20,
              searches_left: 0,
            })
          : status({ searches_used: 19, searches_left: 1 }),
      }),
      [`POST ${SEARCH}`]: () => {
        refused = true
        return {
          status: 429,
          body: {
            detail: {
              code: 'design_quota',
              message: 'Design quota reached. Your team has used all 20 of its design searches.',
            },
          },
        }
      },
    })
    const section = await inspirationSection()
    const user = userEvent.setup()
    await user.type(await section.findByLabelText('What are you designing?'), 'checkout')
    await user.click(section.getByRole('button', { name: 'Search' }))
    const alert = await section.findByTestId('inspiration-quota')
    expect(within(alert).getByText('Design quota reached')).toBeInTheDocument()
    expect(within(alert).getByText(/used all 20 of its design searches/)).toBeInTheDocument()
    expect(section.queryByRole('button', { name: 'Search' })).not.toBeInTheDocument()
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('shows a search error and keeps the form', async () => {
    renderTeam(approved, {
      [`GET ${STATUS}`]: () => ({ body: status() }),
      [`POST ${SEARCH}`]: () => ({
        status: 502,
        body: { detail: { code: 'upstream_error', message: 'Mobbin didn’t answer properly.' } },
      }),
    })
    const section = await inspirationSection()
    const user = userEvent.setup()
    await user.type(await section.findByLabelText('What are you designing?'), 'checkout')
    await user.click(section.getByRole('button', { name: 'Search' }))
    const alert = await section.findByRole('alert')
    expect(within(alert).getByText('That search didn’t work.')).toBeInTheDocument()
    expect(within(alert).getByText('Mobbin didn’t answer properly.')).toBeInTheDocument()
    expect(section.getByRole('button', { name: 'Search' })).toBeInTheDocument()
  })

  it.each([
    ['off', 'inspiration-off', 'FaithTech is still confirming with Mobbin.'],
    ['not_set_up', 'inspiration-not-set-up', 'No Mobbin account connected. Tell an organiser.'],
  ] as const)('explains the %s state without a search box', async (state, testId, message) => {
    const { container } = renderTeam(approved, {
      [`GET ${STATUS}`]: () => ({
        body: status({ state, message, searches_used: null, searches_left: null }),
      }),
    })
    const section = await inspirationSection()
    const box = await section.findByTestId(testId)
    expect(within(box).getByText(message)).toBeInTheDocument()
    expect(section.queryByLabelText('What are you designing?')).not.toBeInTheDocument()
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('says why search is unavailable now (the access rules)', async () => {
    renderTeam(approved, {
      [`GET ${STATUS}`]: () => ({
        body: status({
          state: 'unavailable',
          message: 'Event closed. The build window has ended, so design inspiration is off.',
        }),
      }),
    })
    const section = await inspirationSection()
    expect(
      await section.findByText(/Event closed\. The build window has ended/),
    ).toBeInTheDocument()
    expect(section.queryByRole('button', { name: 'Search' })).not.toBeInTheDocument()
  })

  it('shows loading, then a retry when the status cannot be loaded', async () => {
    renderTeam(approved, {
      [`GET ${STATUS}`]: () => ({ status: 503, body: { detail: { code: 'x', message: 'down' } } }),
    })
    const section = await inspirationSection()
    expect(section.getByRole('status')).toHaveTextContent('Loading design inspiration…')
    expect(
      await section.findByRole('button', { name: 'Try again' }, { timeout: 5000 }),
    ).toBeInTheDocument()
  })

  it('tells someone who is not on the team that only members can search', async () => {
    renderTeam(approved, {
      [`GET ${STATUS}`]: () => ({ status: 404, body: { detail: { code: 'not_found' } } }),
    })
    const section = await inspirationSection()
    expect(
      await section.findByText('Only the team’s members can search for design inspiration.'),
    ).toBeInTheDocument()
  })
})

describe('Design inspiration: keyboard and screen readers', () => {
  it('keeps focus in the search box, ignores a second submit and announces what was found', async () => {
    let release: () => void = () => undefined
    const held = new Promise<void>((resolve) => {
      release = resolve
    })
    const { mock } = renderTeam(approved, {
      [`GET ${STATUS}`]: () => ({ body: status() }),
      [`POST ${SEARCH}`]: async () => {
        await held
        return { body: results() }
      },
    })
    const section = await inspirationSection()
    const user = userEvent.setup()
    const input = await section.findByLabelText('What are you designing?')
    await user.type(input, 'donation flow{Enter}')
    const announce = section.getByTestId('inspiration-announce')
    expect(announce).toHaveAttribute('aria-live', 'polite')
    expect(await within(announce).findByText('Searching Mobbin…')).toBeInTheDocument()
    expect(input).toHaveFocus()
    expect(input).toBeEnabled()
    expect(section.getByRole('button', { name: 'Searching…' })).toHaveAttribute(
      'aria-disabled',
      'true',
    )
    await user.keyboard('{Enter}') // a second submit while the first runs
    release()
    expect(await within(announce).findByText('2 flows for “donation flow”')).toBeInTheDocument()
    expect(input).toHaveFocus()
    expect(callTo(mock, SEARCH).count).toBe(1)
  })

  it('announces when nothing matched', async () => {
    renderTeam(approved, {
      [`GET ${STATUS}`]: () => ({ body: status() }),
      [`POST ${SEARCH}`]: () => ({ body: results({ query: 'zzz qq', results: [] }) }),
    })
    const section = await inspirationSection()
    const user = userEvent.setup()
    await user.type(await section.findByLabelText('What are you designing?'), 'zzz qq{Enter}')
    const announce = section.getByTestId('inspiration-announce')
    expect(await within(announce).findByText('Nothing matched “zzz qq”')).toBeInTheDocument()
  })

  it('moves focus to the quota message when the form goes away, and clears it once searches are back', async () => {
    let stage: 'ready' | 'reached' | 'raised' = 'ready'
    const { client } = renderTeam(approved, {
      [`GET ${STATUS}`]: () => ({
        body: {
          ready: status({ searches_used: 19, searches_left: 1 }),
          reached: status({
            state: 'quota_reached',
            message: 'Quota gone.',
            searches_used: 20,
            searches_left: 0,
          }),
          raised: status({ searches_used: 20, searches_limit: 30, searches_left: 10 }),
        }[stage],
      }),
      [`POST ${SEARCH}`]: () => {
        stage = 'reached'
        return { status: 429, body: { detail: { code: 'design_quota', message: 'Quota gone.' } } }
      },
    })
    const section = await inspirationSection()
    const user = userEvent.setup()
    await user.type(await section.findByLabelText('What are you designing?'), 'checkout{Enter}')
    const alert = await section.findByTestId('inspiration-quota')
    expect(within(alert).getByText('Quota gone.')).toBeInTheDocument()
    await waitFor(() => {
      expect(alert).toHaveFocus()
    })
    // An organiser raises the quota: the next status says there are searches again.
    stage = 'raised'
    await act(async () => {
      await client.invalidateQueries({ queryKey: ['inspiration', 'team-1'] })
    })
    expect(await section.findByLabelText('What are you designing?')).toBeInTheDocument()
    expect(section.getByText(/10 of 30 design searches left/)).toBeInTheDocument()
  })

  it('keeps the results when the count cannot be refreshed, with a small error', async () => {
    let reads = 0
    renderTeam(approved, {
      [`GET ${STATUS}`]: () => {
        reads += 1
        return reads > 1
          ? { status: 503, body: { detail: { code: 'x', message: 'down' } } }
          : { body: status() }
      },
      [`POST ${SEARCH}`]: () => ({ body: results() }),
    })
    const section = await inspirationSection()
    const user = userEvent.setup()
    await user.type(await section.findByLabelText('What are you designing?'), 'donation{Enter}')
    expect(
      await section.findByTestId('inspiration-refresh-failed', {}, { timeout: 5000 }),
    ).toHaveTextContent('We couldn’t check how many design searches your team has left.')
    expect(section.getByRole('list', { name: /Mobbin flows for/ })).toBeInTheDocument()
    expect(section.getByLabelText('What are you designing?')).toBeInTheDocument()
  })
})

describe('mobbinUrl', () => {
  it('lets only plain web addresses through', () => {
    expect(mobbinUrl('https://mobbin.com/screens/1')).toBe('https://mobbin.com/screens/1')
    expect(mobbinUrl('http://127.0.0.1:5000/images/a.png')).toBe(
      'http://127.0.0.1:5000/images/a.png',
    )
    expect(mobbinUrl('http://mobbin.com/a.png')).toBeNull()
    expect(mobbinUrl('javascript:alert(1)')).toBeNull()
    expect(mobbinUrl('data:image/png;base64,AAAA')).toBeNull()
    expect(mobbinUrl('https://user:pw@mobbin.com/a.png')).toBeNull()
    expect(mobbinUrl('not a url')).toBeNull()
    expect(mobbinUrl(null)).toBeNull()
  })
})
