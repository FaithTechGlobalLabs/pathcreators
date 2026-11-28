# E02.S1 spikes: Claude Code through a PathCreators gateway

This is throwaway spike code for story E02.S1. It backs ADR-001, ADR-002, ADR-008 and ADR-009 in `docs/adr/`.
It was all run against **mock upstreams**. No real LLM API was called, and no real Claude login or API key was used.

| Folder | What it is |
| --- | --- |
| `gateway/` | Spike AI gateway (FastAPI + httpx): builder-token auth (GW-01), GW-02 checks, SSE passthrough with metering, provider pool + failover, Anthropic⇄OpenAI translation, `/pc/status` |
| `mocks/` | Scripted mock Anthropic Messages upstream and mock OpenAI-compatible provider (`scenario.py` holds the scripts) |
| `scripts/` | Stack control, sealed Claude Code runner, egress trap, error matrix, demo, build-task runner, TUI capture, mid-stream kill watcher, evidence generators |
| `launcher/` | `creator-spike` (branded launcher), `statusline.sh`, `faithtech-plugin/` (skill, command, output style, SessionStart hook, `bin/`) |
| `build_task/` | Scripted Claude Code build task (`TASK.md`) and its checker |
| `litellm/` | LiteLLM proxy config for the ADR-002 comparison |
| `config/` | Gateway configs: `mock-pool.yaml`, `mock-translation.yaml`, `real-providers.example.yaml` (needs credentials) |
| `evidence/` | Logs from the runs quoted in the ADRs (metadata only, no secrets) |

## Safety model

Claude Code always runs through `scripts/claude_safe.sh`:

- `env -i`, so nothing is inherited: no `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` or cloud credentials
- a throwaway `HOME` and `CLAUDE_CONFIG_DIR` under `$PC_RUN` (default `/tmp/claude-1000/pc-E02.S1/run`)
- an `apiKeyHelper` printing a random fake builder token
- `HTTPS_PROXY` pointing at `scripts/egress_trap.py`, which logs and refuses anything not bound for `127.0.0.1`
- cwd inside `$PC_RUN/work/<box>`

All secrets (mock keys, pepper, builder token) are random per run and live in `$PC_RUN/secrets`, never in the repo. Every server binds `127.0.0.1` on ports 58610–58620 (the live failover test uses 58650–58652).

The mock upstreams log credential headers as short SHA-256 fingerprints only, so tests and evidence can show which credential arrived (the pool key, never the builder token) without containing it.

## Run it

```bash
cd spikes/E02.S1
uv sync                              # Python 3.12 venv in .venv
uv run pytest -q                     # 39 tests: gateway, translation, live failover
./scripts/start_stack.sh             # mocks + egress trap + gateway on :58610
```

### Demo (story E02.S1)

```bash
./scripts/demo.sh                    # branded launcher writes a file; primary switched off; writes again
./scripts/demo.sh --mid-session      # primary SIGKILLed while streaming, during a multi-step session
./scripts/stop_stack.sh
```

The demo prints the files Claude Code wrote, which upstream served each request, and the egress-trap count (expected 0). `config/mock-pool.yaml` puts both mock keys (`primary`, `fallback`) in tier 1, so requests alternate until the primary dies; after that only `fallback` serves. `--mid-session` uses `scripts/kill_mid_stream.py`, which waits for the primary's 2nd tool-step request and SIGKILLs it 2.2 s into the (slow-streamed) response, so the usage log shows `upstream_dropped_mid_stream`. Output: `evidence/demo.txt`, `evidence/demo-mid-session.txt`.

### Regenerating the evidence

| Evidence file | Command |
| --- | --- |
| `demo.txt`, `demo-mid-session.txt` | `./scripts/demo.sh [--mid-session] 2>&1 \| sed 's/\x1b\[[0-9;]*m//g' > evidence/<file>` (strips ANSI colours) |
| `t3-claude-code-midstream-kill.txt` | `./scripts/t3_midstream_kill.sh > evidence/t3-claude-code-midstream-kill.txt` |
| `t2-litellm-vs-gateway-headers.json` | `./scripts/t2_header_compare.sh > evidence/t2-litellm-vs-gateway-headers.json` (needs the LiteLLM venv below) |
| `t3-capability-results.mock.jsonl` | `./scripts/run_build_task.sh <label> --mock` (see T3) |
| `t2-error-matrix.*` | `.venv/bin/python scripts/error_matrix.py` |
| `t4-tui.screen.txt` | the `tui_capture.py` command under T4, with `--snap 10 --send "/faithtech:status" --at 15 --duration 30` |

All of them use the real `claude` CLI through `claude_safe.sh` against the mocks, and stop what they start.

### T2: streaming, tools, long session, errors

```bash
R=/tmp/claude-1000/pc-E02.S1/run
./scripts/claude_safe.sh t2 -p "MOCK:WRITE path=$R/work/t2/hello.txt content=hi" \
    --output-format stream-json --verbose --include-partial-messages --allowedTools Write
PC_CHUNK_DELAY=2.5 ./scripts/start_stack.sh     # slow streaming, for the long session
./scripts/claude_safe.sh t2-long -p "MOCK:LONG steps=16 dir=$R/work/t2-long" --allowedTools Write Bash
.venv/bin/python scripts/error_matrix.py        # 4 status variants × 6 cases, in parallel (~4 min)
```

### T2: LiteLLM comparison

```bash
uv venv /tmp/claude-1000/pc-E02.S1/litellm-venv
VIRTUAL_ENV=/tmp/claude-1000/pc-E02.S1/litellm-venv uv pip install 'litellm[proxy]==1.108.3'
./litellm/run_litellm.sh                         # :58620, same mocks
printf '#!/bin/sh\ncat %s\n' "$R/secrets/litellm_master_key" > $R/device/litellm_helper.sh; chmod +x $R/device/litellm_helper.sh
PC_BASE_URL=http://127.0.0.1:58620 PC_EXTRA_ENV="ANTHROPIC_MODEL=oss-pc ANTHROPIC_DEFAULT_HAIKU_MODEL=oss-pc" \
  PC_SETTINGS_JSON="{\"apiKeyHelper\": \"$R/device/litellm_helper.sh\"}" ./scripts/run_build_task.sh oss-via-litellm --mock
```

### T3: provider pool, build task

```bash
./scripts/run_build_task.sh mock-anthropic-key-pool --mock
PC_GATEWAY_CONFIG=config/mock-translation.yaml .venv/bin/python -m uvicorn gateway.app:app --host 127.0.0.1 --port 58618 &
PC_BASE_URL=http://127.0.0.1:58618 ./scripts/run_build_task.sh mock-oss-via-translation --mock
```

**Real providers (blocked on credentials).** Put the credential file in `<repo>/.secrets/`, using the names in `config/real-providers.example.yaml`. Start the gateway with `PC_PROVIDER=<upstream id> PC_GATEWAY_CONFIG=config/real-providers.example.yaml`, then run `./scripts/run_build_task.sh <upstream id>` **without** `--mock`. The real prompt from `build_task/TASK.md` is sent. If a secret file is missing, the gateway reports `secret '<name>' not found` and the pool fails over or returns 529.

### T4: branding

```bash
CREATOR_BOX=t4 ./launcher/creator-spike -p "MOCK:ECHO" --output-format json </dev/null   # → MARKS-SEEN: …
CREATOR_BOX=t4 ./launcher/creator-spike -p "/faithtech:status" --output-format json </dev/null
# Interactive, to see the status line (seed onboarding/trust in $R/claude-config/.claude.json first):
CREATOR_BOX=t4-tui .venv/bin/python scripts/tui_capture.py --out $R/logs/tui.txt --send "MOCK:ECHO" --at 15 -- ./launcher/creator-spike
```

`MOCK:ECHO` makes the mock answer with every `FT-MARK-*` marker it received. The markers come from the skill, output style, SessionStart hook and command, so the reply proves what Claude Code injected.

## Mock directives

`MOCK:WRITE path= content=`, `MOCK:BASH cmd=`, `MOCK:LONG steps= dir=`, `MOCK:BUILD dir=` and `MOCK:ECHO` (see `mocks/scenario.py`). The mock is stateless: it counts `tool_result`s since the prompt. A restarted or fallback upstream therefore continues the same script, and that is what makes the failover demo seamless.
