# Gateway at event scale: draining and load test (E14.S2)

The AI gateway is the builders' only path to Claude during an event (NFR-05). This page covers
how it stays up through restarts (T1) and how it was measured at the D-04 scale (T2). The
committed results are in [`infra/loadtest/results/`](../../infra/loadtest/results/).

## High availability (T1)

| What | Where |
| --- | --- |
| At least 2 replicas, spread across nodes; the chart refuses fewer in staging and production | `gateway.replicas`, `templates/backend.yaml` |
| PodDisruptionBudget `maxUnavailable: 1` | `templates/backend.yaml` (any role with 2+ replicas) |
| Rolling updates add a pod before removing one (`maxSurge 1`, `maxUnavailable 0`) | `templates/backend.yaml` |
| Readiness gate: `/readyz`, every 2 s, fails from the moment SIGTERM arrives | `gateway.readinessPath`, `proxy/drain.py` |
| Graceful drain on SIGTERM | `proxy/drain.py`, `proxy/serve.py` |
| Envoy: idle connections close on its side first (60 s, below the gateway's 75 s keep-alive); retries only requests that never reached a pod; circuit breakers sized for event-scale streams | `routes.gatewayIdleTimeout`, `routes.gatewayRetries`, `routes.gatewayCircuitBreaker`, `templates/httproutes.yaml` |

### The drain

The chart starts the gateway with `python -m pathcreators.gateway.proxy.serve` (a uvicorn
server whose shutdown drains first) instead of the uvicorn command line. On SIGTERM:

1. `/readyz` answers 503 and every response carries `connection: close`. The pod keeps
   answering for `drain.propagationSeconds` (5 s) while every Envoy proxy drops it from its
   endpoints, then stops listening. No preStop hook is needed: the delay is in the process,
   which sees SIGTERM at once.
2. In-flight requests and SSE streams run to their end, up to `drain.seconds` (180 s) after
   SIGTERM. Streams keep renewing their quota lease (E06.S3) as usual.
3. Streams still open at the bound end with the API's own `overloaded_error` event, on an
   event boundary. Every wait for a chunk is registered, so a stream whose upstream is silent
   is cut too. Claude Code retries, and the retry lands on a ready replica. Each cut stream is
   metered on an estimate capped by its reservation and settles its lease (outcome `drained`)
   within `drain.cutoffSeconds` (15 s).
4. Then uvicorn's shutdown: what is still open gets a 5 s backstop and is cancelled;
   cancelled requests get 10 s for their shielded cleanup (upstream close, usage record, lease);
   only then does the lifespan shutdown flush usage records and close Redis and the database,
   cut off after 15 s.

Worst case from SIGTERM to exit: `drain.seconds + drain.cutoffSeconds + 0.1 + 5 + 10` plus the
lifespan shutdown. The chart refuses a `terminationGracePeriodSeconds` of
`drain.seconds + drain.cutoffSeconds + 31` or less (240 s by default, against 226). A second
signal while draining stops the drain at once. Every pod logs `gateway.drain.begin` and
`gateway.drain.done` (in flight at the start, ended at the bound, left after the cutoff).

A pod killed outright (OOM, a lost node) leaves its leases to expire after
`quota_lease_seconds` (120 s). Tests: `backend/tests/gateway/test_drain.py`.

## Load test (T2)

`infra/loadtest/run.sh up | run | down` (or `all`) on the shared local staging cluster
(`PC_STAGING_*` variables, see [local-staging.md](./local-staging.md)). It tests the backend
image the platform release runs now: deploy the code under test first.

- **up**: two paced mock upstreams (`mock_upstream.py`) with a private CA in the namespace
  `pc-e14s2-loadtest`; the chart re-applied with that image plus an overlay
  (`values-loadtest.yaml`: the gateway trusts and reaches the mocks; `GATEWAY_REPLICAS`); the
  seeded events (`seed.py`).
- **run**: k6 inside the cluster (gates: p95 added latency < 100 ms to the first event and per
  chunk; no dropped stream; no quota refusal and no overloaded error for a normal team; the
  greedy teams refused at least once), through the Envoy edge exactly as Claude Code connects; at
  `RESTART_AT` (+60 s) `kubectl rollout restart` of the gateway; at `FAILOVER_AT` (+200 s)
  mock-a answers 529 for 45 s. Then `seed.py report` (usage outcomes, leases in flight). It
  exits non-zero when the k6 Job fails (a threshold, or a crash); if k6 died before writing
  its summary, `summary.md` says so instead of keeping an earlier run's.
- **down**: `seed.py teardown`, then the chart re-applied without the overlay. Nothing is ever
  rolled back.

**Isolation from other events.** The mocks are upstreams on tier 99 and the load-test events
name them in their routing policies. An event without routing tiers tries every enabled
upstream by its own tier, so the mocks would be its last fallback, or its only upstream on a
cluster without real ones: `seed` refuses to run while any other event without tiers can
still send traffic (its window hasn't closed). On pc-e01s2 that is the case today (four
"Staging Build Night" events without routing policies), so the load test can't be seeded
there until they have one.

**Isolation from the orchestrator.** The seeded teams are approved (the gateway requires it),
and the orchestrator gives every approved team without an environment a namespace and a
database. `seed.py` gives each team, in the same transaction, a placeholder environment in the
terminal `archived` state with no parts: the provisioning sweep skips teams that have one,
removal skips post-event states, and every periodic job selects environments by their parts.
`teardown` deletes the placeholders and the events, is safe to re-run, and fails loudly; if it
finds real environments it rejects the teams so the orchestrator removes them first.

**The model** (D-04 medium, both overlapping events at their busiest): 2 events × 50 teams ×
6 members, every member a builder (D-04: "50 teams × 6 members, about 300 builders"), each
running two concurrent loops (Claude Code's main conversation plus a side request or
subagent; the team quota of 12 concurrent is "two per builder"). A loop: sometimes
`count_tokens`, one streamed answer (0.4–1.6 s prefill, then 3 tokens every 40 ms, 150–1200
tokens; 8–64 KB request bodies), a 1–6 s pause. That is 1,200 builder loops, a deliberate
busiest-hour upper bound. Also: 2 "long" teams whose answers last 5 minutes (past the drain
bound, with pings), 2 greedy teams running 20 loops each with no backoff, and 20 "direct"
loops streaming straight from a mock at the same time (the latency baseline). Events, teams,
builders and loops are all configuration (`EVENTS`, `TEAMS`, `BUILDERS`, `SCALE`, …).

**Latency** is measured per event. The mock stamps every delta with its send time; the pods
share the host clock, so k6 computes each chunk's one-way delay on both paths (1 ms
resolution). "Time to first event minus prefill" removes the mock's scripted prefill. Both
paths pay one TLS handshake per stream from k6; the gateway path adds Envoy, the gateway and
the gateway's pooled TLS connection to the mock.

k6 is v2.4.0 with xk6-sse v0.2.0, built by `run.sh` in the pinned `grafana/xk6` image from the
module source as the Go toolchain verifies it against `sum.golang.org`, with one line fixed
(`k6/xk6-sse-client.sed`); the image is `pc-e14s2-k6-sse` in the cluster's local registry, on
the pinned `grafana/k6:2.4.0` base.

## Results (local staging, 29 Nov 2026)

All runs: 2 events × 50 teams × 6 builders seeded, 12 long and 40 greedy loops, 20 direct
loops, 1 min ramp, 5 min steady, rolling restart at +60 s, mock-a failing for 45 s at +200 s.
The host (32 cores, shared) stayed below a load average of 13.

| Run | Builder loops | Replicas | Normal streams | Dropped | Long answers cut at the bound | Added latency p95: first event / per chunk |
| --- | --- | --- | --- | --- | --- | --- |
| [`results/`](../../infra/loadtest/results/summary.md) (full scale) | 1,200 | 4 | 30,974 | **0** | 12, all `overloaded_error`, 12 `drained` records, 0 settle failures | **+130 ms** / +15.2 ms (over target) |
| [`results/half-scale/`](../../infra/loadtest/results/half-scale/summary.md) (scale-down 0.5) | 600 | 4 | 15,401 | **0** | 12, same | **+23 ms** / +0.8 ms |

Both committed runs predate the fairness and failover gates added later; their summaries pass
them (0 quota refusals and 0 overloaded errors for normal teams).

**Full scale (1,200 loops: 600 builders × 2).** The gateway kept every stream: 0 dropped
during the restart (each pod drained; normal streams finished, the long ones were cut at the
bound with the retryable event and settled, `cut-streams.log`; Redis showed 0 leases in flight
after the run, `report.json`) and during mock-a's failure (no error reached a builder). All
100 teams had every attempt served and no quota refusal; the greedy teams were held back 29,128
times. But the added latency missed the ≤ 100 ms target on 4 replicas at 0.75 CPU each.

**The largest fraction that met every criterion on this stand-in is 0.5** (600 loops: one
D-04 event's 300 builders × 2, spread over both events): 0 dropped, the same restart and
cut-at-bound evidence, failover clean, p95 +23 ms to the first event and +0.8 ms per chunk,
per-team p95 17–86 ms.

**Why full scale didn't fit the stand-in.** Latency needs more replicas (about half a CPU
each), and more replicas need more database connections. With 6 replicas at full scale the
added latency was +26 ms / +1.3 ms until the 512 MiB Postgres stand-in was OOM-killed and 63
streams got a 500 (`earlier/5-…`); with each replica's pool cut to 2 connections Postgres
held, nothing was dropped, and latency was +101 ms (requests waiting for a connection,
`earlier/6-…`). The stand-in is the local-data Terraform module's single Postgres pod (512 MiB,
100 connections), not the managed database production will use.

### What the runs found (`results/earlier/`)

1. **Envoy queued requests for minutes** (`1-envoy-1024-cap.md`). Every SSE stream holds one of
   Envoy's default 1,024 connections and parallel requests per backend; at ~1,200 concurrent
   streams new requests waited behind finishing ones (p95 +35 s, k6 timeouts at 180 s).
   `routes.gatewayCircuitBreaker` raises them to 20,000; the gateway's quotas limit load.
2. **The database was on the hot path** (`2-cache10s-4replicas.md`,
   `3-cache10s-8replicas-postgres-oom.md`). Each replica caches a token's access answers for
   10 s; with 4–8 replicas a token comes back to the same replica less often than that, so
   almost every request queried Postgres four times: p95 +109–117 ms, and with 8 replicas the
   Postgres stand-in was OOM-killed. `gateway.accessCacheSeconds: 45` (`4-cache60s-…` measured
   60 s: +77 ms); manager actions still reach every replica at once through the Redis
   invalidation channel (E06.S4), and the requirement is "within 1 minute".
3. **One process per replica queues before it runs out of CPU.** At 0.75 CPU per process tail
   latency varied from +77 to +130 ms between otherwise identical runs; at about 0.4–0.5 it
   stayed near +25 ms. Plan half a CPU per replica.
4. **Database connections fan out with replicas**: up to 15 per replica (pool 5 + SQLAlchemy's
   overflow 10, which is not configurable today), and during a restart the old and new pods
   overlap. `gateway.databasePoolSize` sets the pool.
5. **Load generator:** xk6-sse left every stream's connection open unless connection reuse is
   off, and a k6 Trend keeps every sample, so per-chunk delays are sampled one delta in four.

Also changed: the upstream pool keeps up to 500 idle connections for 30 s (it kept 100 for
5 s); httpx's per-request INFO line is raised to WARNING (unless the log level is DEBUG).

### Go-live sizing (D-04 medium, two overlapping events)

Measured: one event at its busiest (300 builders × 2 loops) took about 1.5 CPU of gateway;
both took about 3 CPU; 245 MiB per replica at most. Assumptions for production: half a CPU
per replica for latency, a managed Postgres behind a connection pool, Envoy on its own
proxies.

- **Gateway:** 6 replicas (`values-production.yaml`), each requesting 500m CPU and 384 MiB,
  limit 1 GiB, no CPU limit, spread over at least two nodes. A restart or a lost node leaves 5 at
  about 0.6 CPU each, between the measured 0.4–0.5 (+25 ms) and 0.75 (+77–130 ms): expect
  some extra tail latency for the duration, no dropped streams.
- **Database connections:** 6 replicas × 15 = 90, twice that during a restart, plus the API
  and the worker. Use DigitalOcean's connection pool (PgBouncer) in transaction mode, or a
  plan with enough connections; and make SQLAlchemy's overflow configurable (be-core).
- **Access caches:** `gateway.accessCacheSeconds: 45`. A cache shared between replicas
  (Redis) would remove the database from the hot path entirely (gateway-core).
- **Envoy:** 0.9 CPU and 250 MiB at full scale on one proxy: run at least 2 proxies at 0.5 CPU
  each. Circuit breakers as above.
- **Upstream accounts:** about 600 concurrent streams per event at this model's peak (two
  per builder); the per-replica connection cap (`gateway.upstream.maxConnections: 1000`)
  covers it.
