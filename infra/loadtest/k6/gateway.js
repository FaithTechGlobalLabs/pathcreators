// Gateway load test at the D-04 scale (E14.S2.T2). Run by infra/loadtest/run.sh inside the
// cluster, with k6 built with the xk6-sse extension (infra/loadtest/k6/Dockerfile).
//
// Model (D-04 medium: up to 50 teams x 6 members, every member a builder, 2 overlapping
// events; the busiest hour). The teams come from the seed (seed.py: --events, --teams,
// --builders), so the scale is configuration:
//   * every builder runs STREAMS_PER_BUILDER concurrent loops (default 2: Claude Code's main
//     conversation plus a side request or subagent; the team quota's 12 concurrent is "two
//     per builder of a six-person team"). A loop is a Claude Code turn: sometimes
//     count_tokens, then one streamed /v1/messages answer, then a 1-6 s pause while the tool
//     runs or the builder reads;
//   * answers are paced like Sonnet: prefill 0.4-1.6 s, then 3 tokens every 40 ms
//     (75 tokens/s), 150-1200 tokens; request bodies of 8-64 KB (conversation context);
//   * "long" teams: one loop per builder whose answers last LONG_SECONDS (default 300 s,
//     past the gateway's 180 s drain bound), with the API's pings, to watch streams being
//     cut at the bound during a rolling restart;
//   * "greedy" teams: GREEDY_VUS_PER_TEAM loops each with no backoff, far past their quota;
//   * "direct": DIRECT_VUS loops streaming the same answers straight from a mock, the
//     baseline for the gateway's added latency (same host, same moment).
//
// SCALE scales the normal loops only (0.5 = half the builders of every team); the long,
// greedy and direct loops stay. One scenario runs every loop, so a VU's number is its row in
// the slot table and per-team concurrency is exact (at most 12 per team at full scale).
//
// The mock stamps every delta with its send time (<t=MICROS>); the pods share the host's
// clock, so k6 measures each chunk's one-way delay on both paths (1 ms resolution).
//
// Per-team results use thresholds that always pass (count>=0 and so on): they only make k6
// keep the per-team series for handleSummary, which writes the report.

import sse from 'k6/x/sse'
import http from 'k6/http'
import exec from 'k6/execution'
import { check, sleep } from 'k6'
import { Counter, Trend, Rate } from 'k6/metrics'

const CFG = JSON.parse(open(__ENV.LOADTEST_CONFIG || '/config/loadtest.json'))
const GATEWAY = __ENV.GATEWAY_URL // https://gateway.<domain>
const DIRECT = __ENV.DIRECT_URL // https://<mock-b service>:8443 (run.sh faults mock-a)
const SCALE = parseFloat(__ENV.SCALE || '1')
const STEADY = __ENV.STEADY || '5m'
const RAMP = __ENV.RAMP || '1m'
const STREAMS_PER_BUILDER = parseInt(__ENV.STREAMS_PER_BUILDER || '2')
const DIRECT_VUS = parseInt(__ENV.DIRECT_VUS || '20')
const GREEDY_VUS_PER_TEAM = parseInt(__ENV.GREEDY_VUS_PER_TEAM || '20')
const LONG_SECONDS = parseInt(__ENV.LONG_SECONDS || '300')
const CHUNK_MS = 40
const seconds = (d) => (d.endsWith('m') ? parseFloat(d) * 60 : parseFloat(d))
const PLANNED_SECONDS = seconds(RAMP) + seconds(STEADY)

const teamsOf = (kind) => CFG.teams.filter((t) => (t.kind || 'normal') === kind)
const normalTeams = teamsOf('normal')
const events = [...new Set(CFG.teams.map((t) => t.event || 'e1'))].sort()

// The slot table: one row per loop, VU n runs row n-1.
const fixed = []
for (let i = 0; i < DIRECT_VUS; i++) fixed.push({ kind: 'direct', team: 'direct', event: '-' })
for (const t of teamsOf('long')) {
  for (const token of t.builders) fixed.push({ kind: 'long', team: t.name, event: t.event, token })
}
for (const t of teamsOf('greedy')) {
  for (let i = 0; i < GREEDY_VUS_PER_TEAM; i++) {
    const token = t.builders[i % t.builders.length]
    fixed.push({ kind: 'greedy', team: t.name, event: t.event, token })
  }
}
// Normal loops round-robin over teams first, so a scaled-down run spreads over every team.
const normal = []
const maxBuilders = Math.max(...normalTeams.map((t) => t.builders.length))
for (let s = 0; s < STREAMS_PER_BUILDER; s++) {
  for (let b = 0; b < maxBuilders; b++) {
    for (const t of normalTeams) {
      if (b < t.builders.length) {
        normal.push({ kind: 'normal', team: t.name, event: t.event, token: t.builders[b] })
      }
    }
  }
}
const activeNormal = Math.max(1, Math.round(normal.length * SCALE))
const slots = fixed.concat(normal.slice(0, activeNormal))

// Request bodies: a Claude Code-shaped request with context of several sizes.
const filler = 'Context from the repository and earlier turns of the conversation. '
const bodies = [8, 16, 32, 64].map((kb) => filler.repeat(Math.floor((kb * 1024) / filler.length)))

const ttfbOverhead = new Trend('ttfb_overhead_ms', true) // first event minus the mock's prefill
// Mock send -> k6 receive, per delta (Date.now(): 1 ms steps, reads ~0.5 ms low).
const chunkDelay = new Trend('chunk_delay_ms', true)
const streamSeconds = new Trend('stream_seconds')
const streamsOk = new Counter('streams_ok')
const streamsDropped = new Counter('streams_dropped')
const streamsRetryable = new Counter('streams_retryable_error')
const quotaLimited = new Counter('quota_limited')
const servedRate = new Rate('stream_served_rate') // ok / every attempt (refusals included)
const countTokensMs = new Trend('count_tokens_ms', true)

const thresholds = {
  // The story's acceptance criteria: fail the run if broken.
  'ttfb_overhead_ms{path:gateway}': ['p(95)<100'],
  'chunk_delay_ms{path:gateway}': ['p(95)<100'],
  'streams_dropped{kind:normal}': ['count==0'],
  'streams_dropped{kind:long}': ['count==0'],
  'streams_dropped{kind:direct}': ['count==0'],
  'quota_limited{kind:greedy}': ['count>0'], // the quota did bite
  // Fairness: the greedy teams' load never costs a normal team a refusal.
  'quota_limited{kind:normal}': ['count==0'],
  // Failover: no overloaded error (an upstream's 529, a failed failover) reaches a normal
  // builder. The long answers' cut at the drain bound is expected and not gated.
  'streams_retryable_error{kind:normal}': ['count==0'],
}
const keep = {
  count: ['streams_ok', 'streams_dropped', 'streams_retryable_error', 'quota_limited'],
  p95: ['ttfb_overhead_ms', 'chunk_delay_ms'],
}
for (const kind of ['normal', 'long', 'greedy', 'direct']) {
  for (const m of keep.count) {
    if (!thresholds[`${m}{kind:${kind}}`]) thresholds[`${m}{kind:${kind}}`] = ['count>=0']
  }
  thresholds[`stream_served_rate{kind:${kind}}`] = ['rate>=0']
}
for (const path of ['gateway', 'direct']) {
  for (const m of keep.p95) {
    if (!thresholds[`${m}{path:${path}}`]) thresholds[`${m}{path:${path}}`] = ['p(95)>-1000000']
  }
}
for (const e of events) {
  thresholds[`ttfb_overhead_ms{event:${e}}`] = ['p(95)>-1000000']
  thresholds[`chunk_delay_ms{event:${e}}`] = ['p(95)>-1000000']
}
for (const t of normalTeams) {
  thresholds[`ttfb_overhead_ms{team:${t.name}}`] = ['p(95)>-1000000']
  thresholds[`stream_served_rate{team:${t.name}}`] = ['rate>=0']
  thresholds[`quota_limited{team:${t.name}}`] = ['count>=0']
}
thresholds['count_tokens_ms{path:gateway}'] = ['p(95)>-1000000']

export const options = {
  insecureSkipTLSVerify: true, // the stand-in's private CAs; nothing secret crosses
  // xk6-sse builds an http.Transport per stream and keeps its idle connection open after a
  // normal end unless connection reuse is off: tens of thousands of leaked connections in a
  // full run, until new connects failed.
  noVUConnectionReuse: true,
  discardResponseBodies: false,
  summaryTrendStats: ['avg', 'min', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
  scenarios: {
    load: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: RAMP, target: slots.length },
        { duration: STEADY, target: slots.length },
        { duration: '30s', target: 0 },
      ],
      gracefulRampDown: '60s',
      gracefulStop: '90s',
    },
  },
  thresholds,
}

function rand(min, max) {
  return min + Math.random() * (max - min)
}

function shapeOfTurn(long) {
  if (long) {
    return { out: 3 * LONG_SECONDS, ttft: 500, chunk: 1000, body: bodies[1], long: true }
  }
  return {
    out: 3 * Math.round(rand(50, 400)), // 150-1200 tokens
    ttft: Math.round(rand(400, 1600)),
    chunk: CHUNK_MS,
    body: bodies[Math.floor(Math.random() * bodies.length)],
  }
}

function payload(shape, stream) {
  return JSON.stringify({
    model: 'claude-sonnet-4-5',
    max_tokens: 8192,
    stream,
    metadata: { user_id: `lt:out=${shape.out}:ttft=${shape.ttft}:chunk=${shape.chunk}` },
    system: 'You are Claude Code.',
    messages: [{ role: 'user', content: [{ type: 'text', text: shape.body }] }],
  })
}

function headers(token) {
  return {
    'content-type': 'application/json',
    'anthropic-version': '2023-06-01',
    authorization: `Bearer ${token}`,
    'x-api-key': token,
  }
}

// One streamed answer. Returns 'ok', 'limited' (429 from the quota), 'retryable' (an
// overloaded_error event: Claude Code retries it) or 'dropped' (anything else).
function stream(base, token, tags, shape) {
  const started = Date.now()
  let first = 0
  let stopped = false
  let errorEvent = ''
  let failure = ''
  let deltas = 0
  const timeout = shape.long ? `${LONG_SECONDS + 120}s` : '180s'
  const res = sse.open(
    `${base}/v1/messages`,
    { method: 'POST', body: payload(shape, true), headers: headers(token), tags, timeout },
    (client) => {
      client.on('event', (event) => {
        const now = Date.now()
        if (!first) {
          first = now
          ttfbOverhead.add(first - started - shape.ttft, tags)
        }
        if (event.name === 'content_block_delta') {
          // Every 4th delta: a Trend keeps every sample, and a full run streams millions.
          if (!shape.long && ++deltas % 4 === 0) {
            const m = /<t=(\d+)>/.exec(event.data)
            if (m) chunkDelay.add(now - parseInt(m[1]) / 1000, tags)
          }
        } else if (event.name === 'message_stop') {
          stopped = true
        } else if (event.name === 'error') {
          errorEvent = event.data
        }
      })
      client.on('error', (e) => {
        const msg = String(e && e.error ? e.error() : e)
        if (msg.startsWith('unknown event')) return // a JSON (non-SSE) error body
        failure = msg
        client.close()
      })
    },
  )
  const status = res ? res.status : 0
  streamSeconds.add((Date.now() - started) / 1000, tags)
  if (status === 429) {
    quotaLimited.add(1, tags)
    servedRate.add(0, tags)
    return 'limited'
  }
  if (status === 200 && stopped && !errorEvent && !failure) {
    streamsOk.add(1, tags)
    servedRate.add(1, tags)
    return 'ok'
  }
  servedRate.add(0, tags)
  if (status === 200 && errorEvent.includes('overloaded_error')) {
    streamsRetryable.add(1, tags)
    console.log(`retryable: ${JSON.stringify(tags)} after ${Math.round((Date.now() - started) / 1000)}s: ${errorEvent.slice(0, 160)}`)
    return 'retryable'
  }
  streamsDropped.add(1, tags)
  const why = failure || (res && res.error) || errorEvent.slice(0, 160)
  console.warn(`dropped: status=${status} stopped=${stopped} error=${why} ${JSON.stringify(tags)}`)
  return 'dropped'
}

function countTokens(base, token, tags) {
  const body = payload(shapeOfTurn(false), false)
  const r = http.post(`${base}/v1/messages/count_tokens`, body, {
    headers: headers(token),
    tags: { ...tags, name: 'count_tokens' },
    timeout: '30s',
  })
  check(r, { 'count_tokens 200': (x) => x.status === 200 || x.status === 429 })
  if (r.status === 200) countTokensMs.add(r.timings.duration, tags)
}

export default function () {
  const slot = slots[(exec.vu.idInTest - 1) % slots.length]
  if (slot.kind === 'direct') {
    stream(DIRECT, CFG.mock_key, { path: 'direct', kind: 'direct' }, shapeOfTurn(false))
    sleep(rand(1, 6))
    return
  }
  const tags = { path: 'gateway', kind: slot.kind, team: slot.team, event: slot.event }
  if (slot.kind === 'greedy') {
    const result = stream(GATEWAY, slot.token, tags, shapeOfTurn(false))
    sleep(result === 'limited' ? 0.2 : 0.1) // no backoff: a runaway script
    return
  }
  // A long answer only if it can end before the planned load does (k6 would cut it).
  const elapsed = exec.instance.currentTestRunDuration / 1000
  const long = slot.kind === 'long' && elapsed + LONG_SECONDS + 30 < PLANNED_SECONDS
  if (!long && Math.random() < 0.3) countTokens(GATEWAY, slot.token, tags)
  const result = stream(GATEWAY, slot.token, tags, shapeOfTurn(long))
  if (result === 'limited' || result === 'retryable') sleep(rand(1, 3)) // Claude Code backs off
  sleep(rand(1, 6)) // the tool runs, or the builder reads
}

// --- report ------------------------------------------------------------------------------

function val(data, name, stat) {
  const m = data.metrics[name]
  return m && m.values && m.values[stat] !== undefined ? m.values[stat] : null
}

function fmt(x, digits = 1) {
  return x === null || x === undefined || !isFinite(x) ? 'n/a' : Number(x).toFixed(digits)
}

export function handleSummary(data) {
  const g = (name, stat) => val(data, name, stat)
  const teams = normalTeams.map((t) => ({
    name: t.name,
    served: g(`stream_served_rate{team:${t.name}}`, 'rate'),
    p95: g(`ttfb_overhead_ms{team:${t.name}}`, 'p(95)'),
    refused: g(`quota_limited{team:${t.name}}`, 'count') || 0,
  }))
  const active = teams.filter((t) => t.served !== null)
  const served = active.map((t) => t.served)
  const p95s = active.map((t) => t.p95).filter((x) => x !== null)
  const lat = (m, path) => ({
    p50: g(`${m}{path:${path}}`, 'med'),
    p95: g(`${m}{path:${path}}`, 'p(95)'),
    p99: g(`${m}{path:${path}}`, 'p(99)'),
  })
  const kinds = {}
  for (const k of ['normal', 'long', 'greedy', 'direct']) {
    kinds[k] = {
      ok: g(`streams_ok{kind:${k}}`, 'count') || 0,
      dropped: g(`streams_dropped{kind:${k}}`, 'count') || 0,
      retryable: g(`streams_retryable_error{kind:${k}}`, 'count') || 0,
      quota_limited: g(`quota_limited{kind:${k}}`, 'count') || 0,
    }
  }
  const builders = normalTeams.reduce((a, t) => a + t.builders.length, 0)
  const report = {
    scale: SCALE,
    events: events.length,
    teams_per_event: normalTeams.length / events.length,
    builders_seeded: builders,
    normal_loops: activeNormal,
    normal_loops_at_full_scale: normal.length,
    long_loops: fixed.filter((s) => s.kind === 'long').length,
    greedy_loops: fixed.filter((s) => s.kind === 'greedy').length,
    direct_loops: DIRECT_VUS,
    duration: { ramp: RAMP, steady: STEADY },
    streams: kinds,
    ttfb_overhead_ms: { gateway: lat('ttfb_overhead_ms', 'gateway'), direct: lat('ttfb_overhead_ms', 'direct') },
    chunk_delay_ms: { gateway: lat('chunk_delay_ms', 'gateway'), direct: lat('chunk_delay_ms', 'direct') },
    per_event_p95_ms: Object.fromEntries(
      events.map((e) => [e, { ttfb_overhead: g(`ttfb_overhead_ms{event:${e}}`, 'p(95)'), chunk_delay: g(`chunk_delay_ms{event:${e}}`, 'p(95)') }]),
    ),
    count_tokens_ms: { p50: g('count_tokens_ms{path:gateway}', 'med'), p95: g('count_tokens_ms{path:gateway}', 'p(95)') },
    fairness: {
      normal_teams_reporting: active.length,
      served_share_min: served.length ? Math.min(...served) : null,
      teams_with_refusals: active.filter((t) => t.refused > 0).length,
      quota_refusals_normal: kinds.normal.quota_limited,
      team_ttfb_overhead_p95_ms: { min: p95s.length ? Math.min(...p95s) : null, max: p95s.length ? Math.max(...p95s) : null },
    },
    thresholds_passed: Object.values(data.metrics).every((m) => !m.thresholds || Object.values(m.thresholds).every((t) => t.ok)),
  }
  const added = (k, s) => (report[k].gateway[s] === null || report[k].direct[s] === null ? null : report[k].gateway[s] - report[k].direct[s])
  report.added_by_gateway_ms = {
    ttfb_p50: added('ttfb_overhead_ms', 'p50'),
    ttfb_p95: added('ttfb_overhead_ms', 'p95'),
    chunk_p50: added('chunk_delay_ms', 'p50'),
    chunk_p95: added('chunk_delay_ms', 'p95'),
  }
  const r = report
  const k = r.streams
  const text = [
    `# Gateway load test summary (E14.S2)`,
    ``,
    `${r.events} events x ${r.teams_per_event} teams, ${r.builders_seeded} builders; ` +
      `${r.normal_loops} of ${r.normal_loops_at_full_scale} builder loops (scale ${r.scale}), ` +
      `${r.long_loops} long, ${r.greedy_loops} greedy, ${r.direct_loops} direct; ` +
      `ramp ${r.duration.ramp}, steady ${r.duration.steady}.`,
    ``,
    `| | gateway p50 | gateway p95 | direct p50 | direct p95 | added p95 |`,
    `| --- | --- | --- | --- | --- | --- |`,
    `| time to first event, minus prefill (ms) | ${fmt(r.ttfb_overhead_ms.gateway.p50)} | ${fmt(r.ttfb_overhead_ms.gateway.p95)} | ${fmt(r.ttfb_overhead_ms.direct.p50)} | ${fmt(r.ttfb_overhead_ms.direct.p95)} | ${fmt(r.added_by_gateway_ms.ttfb_p95)} |`,
    `| per-chunk delay (ms) | ${fmt(r.chunk_delay_ms.gateway.p50)} | ${fmt(r.chunk_delay_ms.gateway.p95)} | ${fmt(r.chunk_delay_ms.direct.p50)} | ${fmt(r.chunk_delay_ms.direct.p95)} | ${fmt(r.added_by_gateway_ms.chunk_p95)} |`,
    ``,
    `| streams | ok | dropped | retryable error | quota 429 |`,
    `| --- | --- | --- | --- | --- |`,
    ...['normal', 'long', 'greedy', 'direct'].map((n) => `| ${n} | ${k[n].ok} | ${k[n].dropped} | ${k[n].retryable} | ${k[n].quota_limited} |`),
    ``,
    `Per event, p95 first-event overhead / chunk delay (ms): ` +
      events.map((e) => `${e} ${fmt(r.per_event_p95_ms[e].ttfb_overhead)} / ${fmt(r.per_event_p95_ms[e].chunk_delay)}`).join('; ') + '.',
    `Fairness over ${r.fairness.normal_teams_reporting} normal teams: lowest share of attempts served ${fmt(r.fairness.served_share_min, 4)}, ` +
      `${r.fairness.quota_refusals_normal} quota refusals in ${r.fairness.teams_with_refusals} teams; ` +
      `per-team p95 first-event overhead ${fmt(r.fairness.team_ttfb_overhead_p95_ms.min)}-${fmt(r.fairness.team_ttfb_overhead_p95_ms.max)} ms.`,
    `count_tokens through the gateway: p50 ${fmt(r.count_tokens_ms.p50)} ms, p95 ${fmt(r.count_tokens_ms.p95)} ms.`,
    `Thresholds: ${r.thresholds_passed ? 'all passed' : 'FAILED'}.`,
    ``,
  ].join('\n')
  return {
    stdout: `${text}\n===SUMMARY_JSON===\n${JSON.stringify(report, null, 2)}\n===END===\n`,
  }
}
