# ADR-002: AI gateway approach (custom proxy vs. LiteLLM)

- **Status:** Accepted at M0 (ADR-013, orchestrator decision under ADR-011, 2026-11-29). Proven against mock upstreams only. Real-API checks are listed under "What remains to verify".
- **Date:** 2026-11-28
- **Deciders:** Product owner, tech lead
- **Story / requirements:** E02.S1.T2 · A-1, GW-01 … GW-11, GW-14, NFR-05
- **Related:** ADR-001 (upstream mix), ADR-008 (provider pool + translation), ADR-009 (Creator branding), ADR-010 (owner decision: internal use, upstreams)

## Context

Builders run the official Claude Code CLI with no Anthropic login. Claude Code points at the PathCreators AI gateway: `ANTHROPIC_BASE_URL` plus an `apiKeyHelper` that prints the builder token. The gateway must:

- authenticate the builder token (GW-01)
- apply the event, team and quota checks with clear messages (GW-02)
- forward to a pooled upstream with streaming intact (GW-03)
- keep upstream credentials server-side (GW-04)
- meter usage without storing content (GW-05, GW-10)

The implementation plan (§3.2) picked a **FastAPI + httpx SSE passthrough** with a provider-adapter interface, "LiteLLM proxy to be compared in E02.S1". This ADR records that comparison.

## What was built and run

All code is in `spikes/E02.S1/`. How to run it is in that folder's README.

- **Spike gateway** (`gateway/`, about 1,100 lines of Python):
  - builder-token auth, with HMAC-hashed tokens and the pepper held in a secret file
  - GW-02 checks: builder active, team approved / suspended, event window, quota
  - byte-for-byte SSE passthrough with a metering tap
  - metadata-only usage log
  - provider pool with failover
  - Anthropic⇄OpenAI translation (ADR-008)
  - a `/pc/status` endpoint for the Creator status line
- **Scripted mock Anthropic upstream** (`mocks/anthropic_mock.py`):
  - streams SSE with `ping` events and configurable slow chunks
  - emits `tool_use` blocks (Write, Bash, Read, Edit) and continues after the `tool_result`
  - logs every request
- **The real Claude Code CLI (2.1.332)** ran against it, sealed off from any real login (`scripts/claude_safe.sh`):
  - `env -i`
  - a throwaway `HOME` and `CLAUDE_CONFIG_DIR`
  - an `apiKeyHelper` printing a fake builder token
  - `HTTPS_PROXY` pointing at a local **egress trap** that logs and refuses any non-local traffic
- **LiteLLM 1.108.3** (pinned, throwaway venv) ran locally against the same mocks. Claude Code used LiteLLM's `/v1/messages` endpoint.

## Results (Claude Code 2.1.332, mock upstreams)

| Check | Custom spike gateway | LiteLLM 1.108.3 |
| --- | --- | --- |
| Streaming (SSE deltas reach Claude Code live) | ✅ `t2-write`: 26 stream events, text and `input_json_delta` | ✅ |
| Tool use: file really written on disk | ✅ `hello.txt` written | ✅ |
| Long multi-turn session | ✅ 286 s; 20 model requests; 17 tool calls (16 Bash, 1 Write); then a second turn with `--continue`, same session id, 40 messages in the last request; responses up to 15 s each with pings (`evidence/t2-long-session.*`) | Not run long (same mocks; streaming is LiteLLM's well-trodden path) |
| Scripted build task (Write, Bash, Read, Edit, Bash) | ✅ 6 turns, verified by `build_task/check.py` | ✅ |
| Non-Claude provider via translation (mock OpenAI) | ✅ build task passes | ✅ after a workaround: `openai/` sends `/v1/messages` to the OpenAI **Responses** API (404 on chat-only providers); `hosted_vllm/` works |
| Failover when the primary is killed | ✅ Before the request: transparent (`tests/test_live_failover.py::test_primary_killed_before_request_fails_over_invisibly`, `evidence/demo.txt`). **Mid-stream** (primary SIGKILLed while streaming): the stream ends with an `overloaded_error` event, the primary is marked unhealthy and the next request goes to the other key (`tests/test_live_failover.py::test_primary_killed_mid_stream_then_next_request_on_fallback`; real Claude Code: `evidence/t3-claude-code-midstream-kill.txt` from `scripts/t3_midstream_kill.sh`, and `evidence/demo-mid-session.txt` from `scripts/demo.sh --mid-session`, both showing `upstream_dropped_mid_stream`) | ✅ router `fallbacks` served from the fallback (before-request kill only) |
| `anthropic-*` headers forwarded verbatim (docs require it) | ✅ byte-identical, all `anthropic-*` headers | ⚠️ `anthropic-beta`: same set, **re-sorted**; `anthropic-dangerous-direct-browser-access` dropped. Same Claude Code request through both (`evidence/t2-litellm-vs-gateway-headers.json`, from `scripts/t2_header_compare.sh`). Whether LiteLLM keeps betas it doesn't know across versions is not proven. |
| `x-claude-code-*` headers forwarded | ✅ allowlisted by prefix (`gateway/adapters.py`, `test_forwards_anthropic_and_claude_code_headers_only`). Claude Code 2.1.332 sent `x-claude-code-session-id` in the captured request. | ❌ dropped |
| Query string (`?beta=true`, sent by Claude Code) | ✅ forwarded verbatim (`test_query_string_reaches_upstream`; seen upstream in the t2 header run) | ❌ not forwarded |
| Client credentials never reach the upstream | ✅ `Authorization` / `x-api-key` from the client are stripped and replaced by the pool key; the mock logs credential fingerprints only (`test_upstream_never_sees_builder_token`, t2 header run) | ✅ (LiteLLM master key not forwarded) |
| Compressed upstream responses | ✅ the gateway asks for `Accept-Encoding: identity` and decodes if an upstream compresses anyway (`test_asks_upstream_for_identity_encoding`, `test_compressed_upstream_is_decoded_not_passed_raw`) | Not tested |
| Truncated or malformed upstream stream (no `message_stop`, bad JSON) | ✅ ends with an Anthropic `error` event (retryable `overloaded_error`), logged as `outcome: truncated`, upstream marked unhealthy (`test_stream_without_message_stop_ends_with_error_event`, `test_translated_stream_with_bad_json_ends_with_error_event`) | Not tested |
| Mid-conversation `role:"system"` messages when translating to a chat-completions provider | Mapped to `role: system` | Rewritten into user messages ("Operator note (not from the user) …"), which changes what the model sees |
| Builder / team / event semantics (GW-01, GW-02, GW-07, GW-08) | Native: our data model, our messages, our HTTP status | Needs a `custom_auth` hook plus syncing builders/teams into LiteLLM virtual keys and teams (Postgres). Its budget and expiry semantics are not ours. |
| Control of denial status and headers (see the error matrix) | Full | Not verified. Depends on LiteLLM's error mapping. |
| Metering per builder / team / event, metadata only | Native (SSE tap, `usage.jsonl`) | Built in (spend logs in Postgres). Content logging must be turned off explicitly. |
| Footprint | 4 runtime dependencies; venv 13 MB including test tools | 118 packages, 642 MB venv |
| Outbound traffic from Claude Code to anything except the gateway | **0 requests** in every run (egress trap empty) | 0 |

### How gateway errors reach the builder (the error matrix)

`scripts/error_matrix.py` ran the real `claude -p` against gateways that answer the same denial with different HTTP statuses. Every response carried `x-should-retry: false`. Results are in `evidence/t2-error-matrix.jsonl`.

| Denial status | What the builder sees | Time to message | Requests per prompt |
| --- | --- | --- | --- |
| **401 / 403** (the "obvious" mapping) | `Failed to authenticate. API Error: 403 PathCreators: event closed. …` | **~4 min** (244–259 s) | **13–23.** Claude Code re-runs the `apiKeyHelper` and retries 401/403 through its full retry budget, even with `x-should-retry: false`. This matches the docs (<https://code.claude.com/docs/en/errors#automatic-retries>). |
| **400** | `API Error: 400 PathCreators: event closed. …` | 0.4 s | 6 (capability-stripping retries) |
| **429 + `x-should-retry: false`** | `API Error: Request rejected (429) · PathCreators: event closed. …` | **0.4 s** | **1** |
| Token helper exits non-zero (not signed in) | `Your apiKeyHelper script is failing · This usually means you need to re-authenticate with your provider · Run /status to see the script's error` | 2.5 s | 0 |

The full 4 variants × 6 cases are in `evidence/t2-error-matrix.txt`.

**Decision for denials:**

- Policy denials (quota, event closed, window not open, suspended, not approved) return **429 `rate_limit_error` with `x-should-retry: false`**. This is the convention Anthropic's own Claude apps gateway uses for spend limits ("Spend limit reached": <https://code.claude.com/docs/en/errors>).
- A missing or invalid builder token stays **401**, as GW-01's acceptance criterion requires ("No valid token → 401"). The measured cost is that an unknown token takes about 4 minutes to surface. Mitigations:
  - Creator's token helper validates and refreshes locally and **fails fast** (exit non-zero) when it has no valid token. That shows Claude Code's "apiKeyHelper script is failing" in 2.5 s.
  - Window close and suspension never use 401 (they are policy denials).
  - **Recommendation for the orchestrator:** relax GW-01's acceptance to "401, or 429 with `x-should-retry: false`" so unknown tokens can also surface immediately. One config line (`denial_status: {bad_token: 429}`).
- The gateway default implements this (`gateway/auth.py`, `POLICY_STATUS`). It is configurable per denial (`denial_status`).
- All-upstreams-down returns **529** with `x-should-retry: true`, so Claude Code retries it.

## Decision drivers

1. Claude Code compatibility now and as it changes: forward `anthropic-*` headers and body fields verbatim (<https://code.claude.com/docs/en/llm-gateway-protocol>).
2. Exact control over builder-facing errors and their retry behaviour (GW-02, GW-07, CRT-02).
3. Native fit with the PathCreators data model: builders, teams, events, windows, suspend (GW-01 … GW-08).
4. Metadata-only by default (GW-10). A small audit surface. Supply-chain risk.
5. Effort to reach multi-provider failover and translation (GW-12 … GW-15).

## Options considered

1. **Custom FastAPI + httpx proxy with a provider-adapter interface** (the spike).
2. **LiteLLM proxy** in front, with PathCreators auth through `custom_auth` and virtual keys.
3. **Custom proxy for the Anthropic path, plus LiteLLM as a library** only for translation to non-Anthropic APIs (Bedrock event-stream, other providers).
4. **Anthropic's Claude apps gateway** (`claude gateway`). Rejected for now: it requires a gateway address that resolves to **private-network IPs only** and a corporate OIDC IdP. Builder laptops on venue Wi-Fi reach a public endpoint. (<https://code.claude.com/docs/en/claude-apps-gateway>)

## Decision (proposed)

**Option 1, keeping option 3 open:** build the AI gateway as the FastAPI + httpx passthrough proven here, behind the provider-adapter interface.

- Passthrough is byte-for-byte for Anthropic-format upstreams: API key pool, Vertex, and any Anthropic-compatible endpoint. Unknown betas and fields therefore flow through as Claude Code evolves.
- Builder auth and policy checks are native code over Postgres + Redis (implementation plan §3), with the denial statuses above.
- For providers that need translation (Bedrock's event-stream, OpenAI-compatible APIs), use our translation adapter (ADR-008). LiteLLM's provider code may be pulled in **as a library behind the adapter interface**, never as the edge proxy.
- Do **not** put LiteLLM proxy in the request path:
  - It normalises headers instead of passing them through: `anthropic-beta` is re-sorted and the `x-claude-code-*` headers are dropped. Anthropic's gateway guidance asks for verbatim pass-through.
  - Its auth, budget and error model would have to be bent to and kept in sync with ours (builders, teams, events, windows; the denial statuses above).
  - It brings 118 packages / 642 MB onto the hot path, against 4 runtime dependencies for the spike.

## Consequences

- We own the code on the hot path, about 1–2k lines when hardened. We must track Claude Code gateway-protocol changes. The passthrough design keeps that small.
- Fail-over is transparent before the first byte. After bytes have streamed, it costs one extra request: in the t3 run, Claude Code 2.1.332 dropped the cut tool call and sent its own resume prompt ("Your response above was cut off mid-stream…"), which the other key served. The session finished normally.
- Error UX is in our hands. Denials appear at once with our wording, prefixed by Claude Code's `API Error: Request rejected (429) ·`.
- Auto mode, the default permission mode in 2.1.332, sends classifier requests through the gateway. They count against team quota and must be included in capacity planning.

## What remains to verify against the real Anthropic API (blocked on H5: no API key yet)

1. Real SSE event types pass through and are metered correctly: thinking and signature deltas, `server_tool_use`, cache-usage fields (`cache_creation_input_tokens`, `cache_read_input_tokens`) in `message_start` / `message_delta`.
2. Forwarding real response headers: `retry-after`, `x-should-retry`, `anthropic-ratelimit-*`, `request-id`. Check how a real upstream 429 behaves behind our failover (today it fails over, and forwards our own 529 if all fail).
3. `count_tokens` and the `?beta=true` query (forwarded verbatim by the spike), against the real endpoint.
4. A real long session (≥ 30 min) including **auto-compaction** requests and subagent / `x-claude-code-request-class` traffic.
5. Payload sizes (large tool results, images) and timeouts (httpx read 600 s). Response latency overhead of the gateway (NFR-05).
6. Prompt-caching hit rates through the gateway: the attribution block must stay first in the `system` array (we forward the body unchanged except `model`).
7. Whether Anthropic expects per-user identification on requests from a multi-user gateway (ADR-001, optional question 1).

## Evidence

- Code and tests: `spikes/E02.S1/gateway/`, `spikes/E02.S1/tests/` (pytest: 39 passed)
- Runs: `spikes/E02.S1/evidence/` (each file names the script that regenerates it in the spike README):
  - `t2-long-session.usage.jsonl`
  - `t2-long-session.summary.txt`
  - `t2-error-matrix.jsonl`
  - `t2-litellm-vs-gateway-headers.json` (`scripts/t2_header_compare.sh`)
  - `t3-claude-code-midstream-kill.txt` (`scripts/t3_midstream_kill.sh`)
  - `demo.txt`, `demo-mid-session.txt` (`scripts/demo.sh`, `scripts/demo.sh --mid-session`)
  - `t3-capability-results.mock.jsonl`
- LiteLLM config used: `spikes/E02.S1/litellm/config.yaml`
- Anthropic docs (read 2026-11-28):
  - <https://code.claude.com/docs/en/llm-gateway>
  - <https://code.claude.com/docs/en/llm-gateway-connect>
  - <https://code.claude.com/docs/en/llm-gateway-protocol>
  - <https://code.claude.com/docs/en/errors>
  - <https://code.claude.com/docs/en/claude-apps-gateway>
  - <https://code.claude.com/docs/en/settings-reference> (`apiKeyHelper`)
