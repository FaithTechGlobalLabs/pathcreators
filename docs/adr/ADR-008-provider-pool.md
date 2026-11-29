# ADR-008: Upstream provider pool and translation

- **Status:** Accepted at M0 (ADR-013, orchestrator decision under ADR-011, 2026-11-29). The interface, pool, failover and translation are proven against mocks. Every real provider row is pending credentials.
- **Date:** 2026-11-28
- **Deciders:** Product owner, tech lead
- **Story / requirements:** E02.S1.T3 · C-12, D-01, A-9, GW-12, GW-13, GW-14, GW-15
- **Related:** ADR-001 (upstream mix), ADR-002 (gateway approach), ADR-010 (owner decision: upstreams, no subscription seats)

## Context

C-12 puts a **pool of upstreams** behind the AI gateway. The owner decided the mix (ADR-010): an Anthropic API key pool, cloud-provider Claude (Bedrock / Vertex), and other LLM server providers through translation. Claude subscription seats are removed: they are not an upstream type. Each event has a routing policy (GW-13). A failing upstream must fail over without the builder noticing (GW-14). Non-Claude models must pass a capability test before an event may use them (GW-15, A-9).

## What was built

All of it is in `spikes/E02.S1/gateway/`:

- **Provider-adapter interface** (`adapters.py`): `send(path, anthropic_body, headers) → (status, headers, Anthropic-format byte stream)`. The pool only sees this interface.
  - `AnthropicAdapter`: byte-for-byte passthrough. Reads the key from a secret **file** named by `credential_ref` and fails clearly if the file is missing.
  - `VertexAdapter`: same Messages body. The model moves into the `…/publishers/anthropic/models/{model}:streamRawPredict` URL, plus `anthropic_version: vertex-2023-10-16`. Not run against real Vertex.
  - `BedrockAdapter`: **placeholder.** It needs SigV4 or a Bedrock API key, plus AWS event-stream decoding.
  - `OpenAITranslationAdapter`: Anthropic Messages ⇄ OpenAI Chat Completions (`translate.py`), streaming and non-streaming.
  - There is no `subscription` type (ADR-010). An unknown upstream type fails at start-up (`test_subscription_is_not_an_upstream_type`).
- **Upstreams as data** (`config.py`, `config/*.yaml`, GW-12): id, type, endpoint, `credential_ref` (a file name, never a value), `model_map`, capabilities (tool use, streaming, context size), enabled flag.
- **Pool** (`pool.py`, GW-13, GW-14):
  - tiers in policy order, round-robin inside a tier to spread load over keys
  - capability gate: an upstream without tool use is skipped for requests that carry tools
  - allowed-model list with mapping to an event default (GW-11)
  - passive health: a circuit breaker with exponential cooldown, plus half-open retry as a last resort
  - failover on transport errors, missing credentials, 401/403/408/409/429/5xx/529 **before the first byte**
  - failover on 404 (model not served by that upstream) **without** opening its circuit; if no upstream serves the model the 404 is returned, not a retryable 529
  - an upstream counts as having served only once the full response was delivered (stream reached `message_stop`); a truncated stream ends with an `error` event and opens the circuit
  - the gateway also peeks the first chunk, so an upstream that accepts and then dies fails over invisibly
  - usage rows record which upstream served each request and every attempt (`attempts: ["primary:transport: ConnectError", "fallback:http 200"]`)
- **Translation** (`translate.py`, GW-15):
  - system prompt (block list → string), text, images (base64 → data URI)
  - tool definitions, `tool_choice` (auto/any/tool/none)
  - assistant `tool_use` → `tool_calls`; `tool_result` (including `is_error`) → `role: tool`
  - mid-conversation `role: system` entries
  - streaming text, and streamed tool-call argument fragments → `input_json_delta`; text a provider sends after a tool call starts becomes a trailing text block, so a tool block is never closed while its arguments are still streaming
  - `max_tokens` clamped to the upstream's `max_output_tokens` (Claude Code asks for Claude-sized outputs)
  - a provider stream that ends without `[DONE]`/`finish_reason`, or carries invalid JSON, is reported as truncated (no invented `message_stop`)
  - stop reasons, usage
  - Anthropic-only features are dropped: thinking, `cache_control`, server tools such as `web_search_*` / advisor, betas. That loss is the capability gap below.
- **Scripted build task + runner** for real providers (`build_task/TASK.md`, `build_task/check.py`, `scripts/run_build_task.sh`): Write a file, run it, Read, Edit, write and run a test, then report. `check.py` verifies the result on disk and records a capability row.

## Results

### Failover (GW-14), real processes and sockets

| Scenario | Result | Evidence |
| --- | --- | --- |
| Primary killed before the request | Fallback serves. The builder sees nothing. | `tests/test_live_failover.py::test_primary_killed_before_request_fails_over_invisibly` |
| Primary killed mid-stream | The stream ends with the API's own `overloaded_error` event. The primary is marked unhealthy, and the next request (Claude Code's retry or next turn) is served by the fallback. | `tests/test_live_failover.py::test_primary_killed_mid_stream_then_next_request_on_fallback` |
| Primary returns 500 / 429 / 529 | Fails over. The circuit opens, so later requests skip the primary. | `tests/test_gateway.py::test_failover_on_primary_error` |
| Primary's credential file missing | Fails over. The pool status shows `secret 'key_a' not found`. | `test_missing_credential_fails_over_clearly` |
| All upstreams down | 529 `overloaded_error` with `x-should-retry: true`. Claude Code retries. | `test_all_upstreams_down_gives_retryable_529` |
| **Real Claude Code**, primary switched off (SIGTERM) between two writes | Both files written. The usage log shows the other key serving after the kill (`attempts: ["primary:transport: ConnectError", "fallback:http 200"]`). The builder sees nothing. | `evidence/demo.txt` (`scripts/demo.sh`) |
| **Real Claude Code**, primary **SIGKILLed mid-stream** during a 6-step session (2nd tool-step response, 2.2 s in) | The usage log shows `primary upstream_dropped_mid_stream:RemoteProtocolError`; every later request is served by the other key. All 6 steps done; `long-done.txt` written. | `evidence/demo-mid-session.txt` (`scripts/demo.sh --mid-session`) |
| **Real Claude Code**, primary **SIGKILLed mid-stream inside a tool-call block** (3-step session) | The gateway ends the stream with `overloaded_error`. Claude Code's stream shows the response cut with a `tool_use` block still open; it drops the partial tool call and sends its resume prompt ("Your response above was cut off mid-stream…"). That request and all later ones go to the other key. The session finishes: 3/3 steps. No `api_retry` system event was emitted in this run. | `evidence/t3-claude-code-midstream-kill.txt` (`scripts/t3_midstream_kill.sh`) |

### Capability results (scripted build task, real Claude Code 2.1.332)

| Upstream | Path | Streaming | Tool use (Write/Bash/Read/Edit) | Build task | Notes |
| --- | --- | --- | --- | --- | --- |
| Mock Anthropic key pool (2 keys, round-robin in tier 1) | spike gateway, passthrough | ✅ 99 events | ✅ 1/2/1/1 | ✅ pass (6 turns) | Both keys served: `served_by: {primary: 3, fallback: 3}` (`config/mock-pool.yaml`). Proves the wire path and round-robin only. The mock follows a script. |
| Mock OpenAI-compatible "non-Claude" model | spike gateway, **our translation** | ✅ 123 events | ✅ 1/2/1/1 | ✅ pass (6 turns) | Proves translation, including streamed tool-call fragments (`config/mock-translation.yaml`). |
| Mock OpenAI-compatible model | LiteLLM 1.108.3 translation | ✅ | ✅ | ✅ pass | Needs `hosted_vllm/`, because `openai/` uses the Responses API. Rewrites system messages. |
| Mock Anthropic | LiteLLM 1.108.3 passthrough | ✅ | ✅ | ✅ pass | Re-sorts `anthropic-beta` and drops the `x-claude-code-*` headers (ADR-002). |
| **Anthropic API key pool (real)** | spike gateway | pending | pending | **pending credentials** (H5: `.secrets/anthropic_api_key`, `.secrets/anthropic_api_key_pool_b`) | Upstream mix decided (ADR-010); only the keys are missing. |
| **Cloud Claude: Vertex (real)** | spike gateway, `VertexAdapter` | pending | pending | **pending a GCP project + access token** | Adapter written; untested against the real service. |
| **Cloud Claude: Bedrock (real)** | not built | — | — | **pending an AWS account; adapter to build** | Use LiteLLM's Bedrock provider as a library, or boto3. Claude Code's own Bedrock gateway mode (`CLAUDE_CODE_USE_BEDROCK` + `ANTHROPIC_BEDROCK_BASE_URL`) is an alternative but needs a Bedrock-format gateway. |
| **Non-Claude provider (real)** | spike gateway, translation | pending | pending | **pending provider choice + key** | This is the real A-9 test: whether a model can drive Claude Code's tools well. A mock cannot answer that. |

Raw rows: `spikes/E02.S1/evidence/t3-capability-results.mock.jsonl`.

## Decision drivers

- One interface, many upstreams. Policy changes are configuration (C-12, GW-12, GW-13).
- Builders never notice an upstream failure beyond a short delay (GW-14).
- Non-Claude models only where they really work with Claude Code (GW-15). Anthropic states it "doesn't support routing Claude Code to non-Claude models through any gateway" (<https://code.claude.com/docs/en/llm-gateway>).
- Credentials are data, write-only, never on devices (GW-04, GW-12).

## Options considered

1. **Own adapter interface + pool + translation** (the spike), with LiteLLM provider code optionally used as a library inside adapters.
2. **LiteLLM router as the pool** (fallbacks, cooldowns, many providers built in). Its proxy-level header normalisation and system-message rewriting conflict with Anthropic's pass-through guidance for Claude Code (ADR-002). Its router can be used without the proxy, but it would still own the request shape.
3. **Single upstream.** Rejected in the plan: no resilience, no cost choice.

## Decision (proposed)

- Keep **option 1**: the adapter interface, tiered pool, passive health with circuit breaker, and pre-first-byte failover proven here.
  - In production, health state and round-robin counters move to Redis (implementation plan §3) so all gateway replicas agree.
  - Add an active health probe (a cheap `count_tokens` call) so the pool recovers without waiting for traffic.
- **Translation:** keep our Anthropic⇄OpenAI-Chat translator for OpenAI-compatible providers. For **Bedrock**, wrap LiteLLM's Bedrock provider or boto3 behind `BedrockAdapter`, with a pinned version. That is option 3 of ADR-002.
- **Non-Claude upstreams are enabled per event only after the GW-15 capability test** (ADR-010): `scripts/run_build_task.sh <provider>` must pass on that exact provider and model, and the row is recorded here. Tag each upstream with its capability level (tool use, streaming, context) and let the capability gate refuse requests a model can't serve.
- **Mid-stream failures** end with an `overloaded_error` SSE event and the circuit opens. We do not replay mid-stream on another upstream, because that could duplicate tool calls (Claude Code's own rule: <https://code.claude.com/docs/en/errors#automatic-retries>).

## Consequences

- The real API-key, Vertex, Bedrock and non-Claude rows cannot be completed until credentials exist (H5 and cloud accounts). The upstream mix itself is decided (ADR-010). The runner is ready. Each row takes about 2 minutes once a key is in `.secrets/`.
- Translation loses Anthropic-only features: extended thinking, prompt caching, server tools, beta tools such as tool search. Claude Code degrades (no caching means higher cost; no thinking). This is why non-Claude providers are a gated, opt-in tier.
- Model mapping per upstream (`model_map`) lets a Claude Code default like `claude-opus-5-5` be served as a specific cloud model id (e.g. `claude-sonnet-4-5@20250929` on Vertex). Usage records keep both the requested and the served model.

## How a human completes the real rows (later)

1. Put the credential file in `.secrets/`, named as in `spikes/E02.S1/config/real-providers.example.yaml`. Never paste the value anywhere else.
2. Start the gateway on that config: `cd spikes/E02.S1 && PC_PROVIDER=anthropic-key-1 PC_GATEWAY_CONFIG=config/real-providers.example.yaml .venv/bin/python -m uvicorn gateway.app:app --host 127.0.0.1 --port 58610`. Run `scripts/setup_run.py` first, for the builder state and token helper.
3. Run `scripts/run_build_task.sh anthropic-key-1` (without `--mock`, so the real prompt from `build_task/TASK.md` is sent). Copy the printed JSON row into the table above.
4. Repeat for `vertex-claude` (set `PC_VERTEX_PROJECT`, mint `.secrets/vertex_access_token`) and for one OpenAI-compatible provider (`PC_OAI_BASE_URL`, `PC_OAI_MODEL`).

## Evidence

- Code: `spikes/E02.S1/gateway/{adapters,pool,translate}.py`
- Tests: `spikes/E02.S1/tests/test_translate.py`, `tests/test_gateway.py`, `tests/test_live_failover.py`
- Runs: `spikes/E02.S1/evidence/t3-capability-results.mock.jsonl` (`scripts/run_build_task.sh … --mock`), `evidence/demo.txt` and `evidence/demo-mid-session.txt` (`scripts/demo.sh [--mid-session]`), `evidence/t3-claude-code-midstream-kill.txt` (`scripts/t3_midstream_kill.sh`)
- Docs:
  - <https://code.claude.com/docs/en/llm-gateway>
  - <https://code.claude.com/docs/en/llm-gateway-protocol> (feature pass-through, non-Anthropic upstreams)
  - <https://code.claude.com/docs/en/errors#automatic-retries>
