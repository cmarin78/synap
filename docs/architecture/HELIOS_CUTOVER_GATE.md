# Helios Cutover Gate — Wave 6 E2E Integration

Status: **GO for merge** — pure-Helios branch verified end-to-end against an
isolated mock Infernus upstream; **NO-GO for retiring the Python runtime** until
the live blockers below are closed.

- Branch: `hl/06-e2e-integration` (base `51ab17c`, tracks
  `feat/helios-migration`)
- Target runtime: Helios v4.22.0 (`/home/cmarin78/.local/bin/helios`)
- Report date: 2026-12-31
- Wave 10B update: branch `hl/10b-kronos-live` (base `f78dbb3`) closed
  **Blocker 2** on 2026-12-31 with `./scripts/verify_kronos_live.sh` against an
  isolated `kronos --serve` (KRONOS 2.0.0). Target contract Helios v4.23.0;
  workspace binary reports v4.24.0.
- Wave 11 update: branch `hl/11-mcp-stdio-driver` (base `cf0d3ef`) closed
  **Blocker 5** on 2026-12-31: native `target/synap-mcp` (2,280,440 B) speaks
  newline-delimited JSON-RPC 2.0 over stdio inside one open nano-jail, with
  fail-closed registry-tag to sandbox-capability mapping. Live piped stdio
  smoke: 7/7 checks PASS (see section 3.6).
- No merge to `main`, no git tag and no background daemon were left by this
  branch; `v0.1-python` is an operator action in the pre-merge checklist.

## 1. Cutover matrix

| Surface | Implementation | Cutover status | Evidence / remaining condition |
| :--- | :--- | :--- | :--- |
| Pure contracts under `hl/` | 58 `.hl` files, 36,124 lines, sibling-only imports | **100% pure Helios** | `./scripts/check_helios.sh --build`: 0 diagnostics; 544/544 tests pass |
| `synap-gateway` | `hl/gateway/main.hl` native binary (`std::http`, `std::fs`) | **Helios binary; mock E2E PASS** | Mock Infernus E2E: health, cluster status, proxy, SSE, traversal 403, sensory 503 |
| `synap-cli` | `hl/cli/main.hl` native binary (`std::http`, `std::fs`) | **Helios binary; mock E2E PASS** | `status --json` parity with gateway, `graph stats --json`, `--help` |
| `synap-probes` | `hl/probes.hl` native binary (`std::http`) | **Helios binary; mock E2E PASS** | `health`, `slots`, `model` against mock and gateway |
| Live HTTP / PG sockets | `std::http`, `std::db` | **Gated by platform** | Requires `HELIOS_HTTP_ALLOW_LIVE=1` and native binaries; set in E2E script |
| `src/` Python stack | FastAPI gateway, CLI, storage adapters, pipeline, workers | **Optional / transitional fallback** | Not removed in this wave; keep `v0.1-python` tag before merge |
| Graph storage (`libkuzu`) | KùzuDB via Python `libkuzu` FFI; `hl/storage/graph.hl` is pure contracts | **Transitional FFI** | Pure `std::graph` is not production-scale: 2k nodes / 8k edges build took 22,934.72 ms (handoff benchmark); use `std::ffi libkuzu` or keep Kùzu behind `GraphStore` until Kronos adds graph traversal |
| `helios-infernus` (`hl-server`) | External Helios inference server; gateway defaults to HTTP Infernus | **External runtime dependency** | Mock verified; real GPU GGUF + `hl-server` live run remains a post-merge gate |
| TinyASR | `hl/sensory` spec + validation contracts; INT4 Zipformer packs 30–38 MiB/language | **Optional / not shipped** | No ONNX graph/tokenizer/feature extractor bridge in pure Helios; default stays `faster_whisper`; weights absent |
| Sensory STT/TTS/vision | `hl/sensory/*.hl` contracts; gateway `/api/sensory/*` + audio/vision/presence routes | **Honest 503 readiness** | No fake transcript/voice/face output; `faster-whisper`, Kokoro and SCRFD/ArcFace weights are not installed |
| Kronos / PG v3 | `hl/storage/kronos_wal.hl` SQL/DSN contracts + `std::db::pg_*` wrappers; `hl/storage/kronos_e2e.hl` native smoke binary | **Verified live (Wave 10B, 2026-12-31)** | `./scripts/verify_kronos_live.sh`: 8/8 checks PASS, `KRONOS_LIVE_RESULT: PASS`; isolated temp data dir + ephemeral port + throwaway random password; 23505/42703/`INSERT OR REPLACE` verified; DuckDB adapter remains Python-side (no DuckDB in `std::db`) |
| MCP server | `hl/mcp/*.hl` contracts + `hl/mcp/capabilities.hl` + `hl/mcp/main.hl` native `target/synap-mcp` | **Native stdio driver PASS (Wave 11, 2026-12-31)** | Live piped stdio 7/7 checks PASS: `initialize`, silent notification, `tools/list` (17), pure `tools/call` inside open jail without `-32001`, `-32700` malformed JSON, `-32602` unknown tool/invalid params, EOF exit 0; jail capabilities `pure,net,sys,fs`; see sections 3.6 and 4 |
| Workspace / core / retrieval | `hl/workspace`, `hl/core`, `hl/retrieval` pure contracts | **100% pure Helios** | 18 + 36 + 34 tests pass; ONNX reranker probe exists, cross-encoder inference needs tokenizer bridge |
| Gateway ReAct/tool parser | `hl/gateway/react_parser.hl`, `react_runtime.hl` | **100% pure Helios** | 50 gateway tests pass; no network in pure parser/runtime |

### 1.1 Pure-Helios test inventory (all 58 files)

| Package | Files | Tests | Notes |
| :--- | ---: | ---: | :--- |
| `hl/core` | 4 | 36 | Prompt fragments, 4-zone context, micro-agents, session |
| `hl/storage` | 5 | 50 | Types, text fold, Kronos WAL contracts, Kronos live e2e, graph activation |
| `hl/retrieval` | 5 | 34 | Text, lexical BM25, vector, reranker, RRF stack |
| `hl/pipeline` | 5 | 50 | Unit of work, eviction, Hebbian decay, triples, async worker |
| `hl/multiverse` | 2 | 25 | Branch forest and dead-end propagation |
| `hl/reasoning` | 6 | 76 | Critic, MCTS, inner dialogue, curiosity, post-mortem, guards |
| `hl/gateway` | 9 | 60 | Config, JSON util, probes, proxy, static, ReAct parser/runtime, UI, main |
| `hl/mcp` | 6 | 39 | Protocol/jail lifecycle, registry, host CLI, web search, capabilities map, stdio main |
| `hl/inference` | 3 | 36 | Infernus config, HTTP client, supervisor |
| `hl/workspace` | 2 | 18 | Path filter and indexer |
| `hl/sensory` | 3 | 40 | Audio, vision and registry readiness contracts |
| `hl/cli` | 7 | 80 | Args, chat, slash commands, status, supervisor, TUI, main |
| `hl/probes.hl` | 1 | 0 | Standalone binary entry |
| **Total** | **58** | **544** | 544 passed, 0 failed |

## 2. Wave 6 wiring (this branch)

- `hl/gateway/config.hl` — Infernus defaults: `SYNAP_INFERENCE_BACKEND`
  defaults to `infernus` (validated), GPU/Infernus URL precedence is
  `SYNAP_INFERNUS_URL` -> `SYNAP_GPU_MASTER_URL` -> `http://127.0.0.1:8081`,
  plus `SYNAP_HARDWARE_RAM_LABEL`, `SYNAP_GATEWAY_URL`, `SYNAP_SEARXNG_URL`,
  `SYNAP_DB_PATH` and `SYNAP_WAL_PATH` defaults matching `hl/cli/status.hl`.
- `hl/gateway/probes.hl` — `/api/cluster/status` now includes the same six
  components and `online_count` as `synap-cli status` (`gpu`, `cpu`, `gateway`,
  `searxng`, `storage`, `docker`), while retaining the FastAPI
  `gpu_master`/`cpu_pool`/`routing`/`search` shape. `/health` reports
  `inference_backend` and `active_universes: 0`. `/api/sensory/*` and the
  audio/vision/presence routes return an honest `503` JSON readiness failure.
- `hl/gateway/main.hl` — Routes sensory paths to the honest `503` readiness
  response before static/proxy handling.
- `hl/mcp/protocol.hl` — Adds `McpJail` and
  `mcp_jail_open`/`mcp_jail_close`/`mcp_jail_dispatch`/
  `mcp_jail_handle_request` around `std::sandbox::jail_create` /
  `jail_close`; tool dispatch inside an open nano-jail no longer returns
  `-32001`, while a closed jail still fails closed with `-32001`.
- `scripts/verify_helios_e2e.sh` — Builds all three binaries, runs all Helios
  test suites, starts an isolated mock Infernus on an ephemeral localhost port,
  exercises gateway/CLI/probes/SSE/traversal/sensory/teardown, and traps
  `EXIT`/`INT`/`TERM` to kill every child.

## 3. Verification evidence

### 3.1 Build and static checks

```console
$ ./scripts/check_helios.sh --build
# 51 files checked, 0 diagnostics
built: target/synap-cli      747072 bytes
built: target/synap-gateway  1196592 bytes
built: target/synap-probes   780312 bytes
```

### 3.2 Unit tests across `hl/`

```console
$ ./scripts/verify_helios_e2e.sh
PASS: helios test suites (51 files, 482 tests, 482 passed, 0 failed, requirement >= 477)
```

Baseline before Wave 6 was 477 tests; Wave 6 adds 5 (`config.hl` 2,
`probes.hl` 2, `protocol.hl` 1) for 482 total.

### 3.3 Mock E2E run (recorded 2026-12-31)

Environment: isolated ephemeral localhost ports, mock Infernus upstream,
gateway `--gpu-url` pointing at the mock, CPU worker URL intentionally closed
to verify fail-closed offline status, absent Kùzu/DuckDB paths, ambient search
keys/settings unset.

| Check | Result |
| :--- | :--- |
| Build all 3 binaries | PASS (`synap-cli` 747,072 B, `synap-gateway` 1,196,592 B, `synap-probes` 780,312 B) |
| All `helios test` suites | PASS — 51 files, 482 tests, 482 passed, 0 failed |
| `mock Infernus` ready | PASS — 60 ms |
| `synap-gateway` ready | PASS — 0 ms (below 10 ms `/proc/uptime` tick) |
| `synap-cli status --json` | PASS — exit 0 |
| `synap-cli graph stats --json` | PASS — reads `/api/graph/stats` through gateway |
| `synap-cli --help` | PASS — usage printed |
| `synap-probes health/slots/model` | PASS — mock + gateway health, 2 slots, `mock-infernus` |
| `GET /health` | PASS — `status: ok`, `engine: synap-gateway-hl`, `inference_backend: infernus`, `active_universes: 0` |
| `GET /api/cluster/status` GPU probe | PASS — online, `model: mock-infernus`, `model_source: measured` |
| `GET /api/cluster/status` CPU offline | PASS — offline, `model_source: configured` |
| `GET /api/cluster/status` routing/search | PASS — weighted-fair-queueing, prefix cache `0.2308`, search `auto` -> `searxng` |
| `GET /api/cluster/status` six components | PASS — `gpu,cpu,gateway,searxng,storage,docker`, `total: 6`, consistent `online_count` |
| Cluster status parity with `synap-cli` | PASS — exact component JSON, `online_count`, `total` equality |
| `GET /v1/models` | PASS — `mock-infernus` served |
| `POST /v1/chat/completions` non-stream | PASS — `mock reply` passthrough |
| `POST /v1/chat/completions` SSE | PASS — `text/event-stream`, `Hello` + `from Infernus` + `[DONE]` |
| Sensory honest 503 (4 routes) | PASS — `/api/sensory/readiness`, `/api/vision/status`, `/api/audio/transcribe`, `/api/presence/briefing` |
| Reverse proxy `/api/tools` | PASS — proxy passthrough to mock |
| Static traversal guards (3 variants) | PASS — `403` for `/static/../README.md`, `/static/%2e%2e/README.md`, `/static/..%2f..%2fREADME.md` |
| Teardown | PASS — zero orphan gateway/mock processes; trap covered `EXIT`/`INT`/`TERM` |

Recorded timings (from the script's `E2E_TIMING` lines):

| Phase | Measured |
| :--- | ---: |
| Mock Infernus startup | 60 ms |
| Gateway startup | 0 ms (<10 ms tick) |
| `synap-cli` checks | 30 ms |
| `synap-probes` checks | 30 ms |
| HTTP/E2E check block | 80 ms |
| HTTP checks inside Python harness | 30 ms |
| SSE first chunk | 0.4 ms |
| SSE stream total | 15.7 ms |
| Full script wall time (build + 482 tests + E2E) | ~4.3 s |

### 3.4 What was **not** verified live in Wave 6

- No GPU `helios-infernus`/`hl-server` GGUF run; the mock validates the wire and
  streaming contract, not real model throughput or KV cache behavior.
- No live Kronos PostgreSQL run in Wave 6; closed in Wave 10B (see section 3.5).
- No Kokoro / faster-whisper / TinyASR / SCRFD / ArcFace weights; sensory
  routes correctly remain 503.
- No live MCP stdio loop in Wave 6; closed in Wave 11 (see section 3.6).

### 3.5 Wave 10B live Kronos PG v3 E2E (recorded 2026-12-31)

Command: `./scripts/verify_kronos_live.sh` -> exit 0, `KRONOS_LIVE_RESULT: PASS`.

Environment: isolated `kronos --serve` (KRONOS 2.0.0) on an ephemeral
`127.0.0.1` port with a temporary `--data-dir`, private `--socket` and
`--local-port`, and a throwaway random `KRONOS_ROOT_PASSWORD` generated per
run; `HELIOS_HTTP_ALLOW_LIVE=1`; native binary built with `helios build`
(workspace reports v4.24.0 vs v4.23.0 target contract). Pure
`hl/storage/kronos_wal.hl` was not modified: live testing revealed no bug.

| Check | Result |
| :--- | :--- |
| `live_init_schema` | PASS — 4/4 statements applied (`events`, `norm_content` migration, `epoch_summaries`, `wal_meta`) |
| insert + `fetch_event` | PASS — insert returned 1 row; `fetch_event("e0")` round-tripped all 6 columns |
| `INSERT OR REPLACE` upsert | PASS — replaced `sum-1` (`summary=segunda version`, `end_turn=2`, `key_entities=acme,beta`), row count stayed 1 (`upsert_rows=1`) |
| ordered turn query | PASS — `ORDER BY turn_index DESC LIMIT 3` returned `[e2, e1, e0]` (turn indices `2,1,0`), `turn_index` in `SELECT` |
| `search_verbatim` accent-folded LIKE | PASS — `CORRUPCIÓN` -> `corrupcion` (3x) + `credencial_s` -> `credencial.s` (1x) returned `[e0=4 hits, e1=1 hit]`; USER `¿Corrupción?` excluded |
| duplicate PK fail-closed | PASS — SQLSTATE `23505`: `db: pgwire: the server refused the statement: duplicate key value violates unique constraint (23505)` |
| ORDER BY missing column fail-closed | PASS — SQLSTATE `42703`: `db: pgwire: the server refused the statement: the column of the order does not exist (42703)` |
| Teardown | PASS — trap covered `EXIT`/`INT`/`TERM`; zero processes referencing the temp data dir; temp dir removed; pre-existing `kronos --serve` PID `1668444` untouched |

Exact timings (second recorded run; µs unless noted):

| Operation / phase | Measured |
| :--- | ---: |
| `kronos --serve` startup | 60 ms |
| `helios build` (`target/synap-kronos-e2e`, 2,568,208 B) | 380 ms |
| e2e binary wall | 50 ms |
| `live_init_schema` (4 statements) | 12,384 µs |
| single `insert_event` | 2,055 µs |
| `fetch_event` | 2,899 µs |
| `INSERT OR REPLACE` upsert (seed + replace + fetch) | 4,333 µs |
| ordered `fetch_turns` query | 3,432 µs |
| `search_verbatim` (2 weighted patterns) | 5,310 µs |
| duplicate PK fail-closed insert | 2,118 µs |
| ORDER BY 42703 fail-closed query | 2,980 µs |
| instrumented e2e total | 44,467 µs |

### 3.6 Wave 11 live MCP stdio smoke (recorded 2026-12-31)

Command: piped stdin to `target/synap-mcp` (7 lines: `initialize`,
`notifications/initialized`, `tools/list`, `tools/call` on pure
`deep_reasoning`, malformed JSON line, unknown tool `tools/call`, missing
required argument `tools/call`), then EOF. Exit code 0, wall 2.56 ms,
stderr empty, 6 stdout lines for 7 inputs (notification silent).

Build: `./scripts/check_helios.sh --build` -> 0 diagnostics across 58 files;
`target/synap-mcp` 2,280,440 B. Capability map tests: `helios test
hl/mcp/capabilities.hl` -> 5 tests, 5 passed, 0 failed (17/17 tools resolve,
26 tags, zero unknown, unknown/wildcard tags fail closed with `Error`).
Broader jail smoke also verified non-pure tools inside the same open jail:
`web_search` (`net`), `workspace_map` (`fs`), `host_cli` (`sys`) and
`workspace_exec` (`sys`) return `isError: false`, no `-32001`.

| Stdio check | Result |
| :--- | :--- |
| 1. `initialize` | PASS — `jsonrpc: "2.0"`, `id: 1`, `result.serverInfo: {"name":"synap-mcp","version":"0.1.0"}`, `protocolVersion: "2024-11-05"` |
| 2. `notifications/initialized` | PASS — zero stdout output (6 responses for 7 inputs) |
| 3. `tools/list` | PASS — 17 tools: `web_search,verify_source,host_cli,docker_sandbox,orchestra_sandbox,deep_reasoning,ocr,record_dead_end,spawn_subagent,git_clone,git_inspect,workspace_index,workspace_map,workspace_query,workspace_inspect,workspace_write,workspace_exec` |
| 4. `tools/call` pure tool inside open jail | PASS — `deep_reasoning` returns `{"tool":"deep_reasoning","capability":"pure","arguments":{"problem":"why is the sky blue"},"pii_redacted":0}` with `isError: false`, no `-32001` |
| 5. Malformed JSON line | PASS — `{"jsonrpc":"2.0","id":null,"error":{"code":-32700,"message":"the request is not JSON: invalid literal"}}` |
| 6. Unknown tool / invalid params | PASS — unknown tool -> `-32602` `the tool does not exist`; missing required field -> `-32602` `the arguments hold no \`problem\`` |
| 7. EOF exit | PASS — exit code 0, jail closed cleanly |

Capability mapping (`hl/mcp/capabilities.hl`, fail-closed, least privilege):
`core`/`reason` -> `pure`; `search` -> `net`; `execute`/`delegate`/
`diagnostics` -> `sys`; `workspace`/`write`/`git`/`vision`/`memory`/`code` ->
`fs`. Server-wide jail union: `pure,net,sys,fs` (no wildcard, no `io` grant).
Each tool registers its highest-privilege mapped capability as `required_cap`.

## 4. Remaining blockers

1. **Live GPU inference cutover — VERIFIED (2026-12-31)** — ran
   `target/synap-gateway` against a real GPU `hl-server`
   (`/home/cmarin78/Documents/Projects/pi/helios-infer/target/hl-server`,
   `HELIOS_GPU_BACKEND=vulkan`, NVIDIA GeForce RTX 4060 Ti, `gpu_adapter:
   helios-vulkan`) with `qwen2.5-0.5b-instruct-q8_0.gguf`
   (`675,710,816` B, `--kv-dtype f16 --ctx 4096 --max-tokens 512`) on
   ephemeral localhost ports. Commands used:
   `env HELIOS_GPU_BACKEND=vulkan HELIOS_HTTP_ALLOW_LIVE=1 <hl-server> --model
   <gguf> --kv-dtype f16 --ctx 4096 --max-tokens 512 --port <ephemeral>` and
   `env HELIOS_HTTP_ALLOW_LIVE=1 target/synap-gateway --host 127.0.0.1 --port
   <ephemeral> --gpu-url http://127.0.0.1:<hl-server-port> ...`.
   Results:
   - Startup: `hl-server` ready in **1,839 ms** (resident runner, `/health`
     200); `synap-gateway` ready in **6 ms**.
   - Endpoints: `/health` `{"status":"ok","engine":"helios-infernus",
     "resident":true,"model":"qwen2.5-0.5b-instruct-q8_0.gguf"}`; `/props`
     `model_alias=qwen2.5-0.5b-instruct-q8_0.gguf`, `n_ctx=4096`,
     `n_predict=512`, `total_slots=1`; `/slots` one idle slot (`n_ctx=4096`);
     `/v1/models` served `qwen2.5-0.5b-instruct-q8_0.gguf` directly and through
     the gateway; `/metrics` exposes `llamacpp:prompt_tokens_cached_total`
     (`0` before generation, `14` after).
   - Non-stream `POST /v1/chat/completions` (`max_tokens=24`, `temperature=0`):
     HTTP 200, **131.4 ms** client wall, `prompt_tokens=15`,
     `completion_tokens=9`, server `timings`: `load_ms=1.351`,
     `prefill_ms=31.502` (`476.16 tok/s`), `cached_tokens=0`,
     `decode_ms=60.959` (`147.64 tok/s`); content `"Hello! How can I assist
     you today?"`.
   - SSE `POST /v1/chat/completions` (`stream=true`): `text/event-stream;
     charset=utf-8`, 9 content chunks, **TTFT 14.3 ms**, **total 42.6 ms**
     (~247.2 tok/s whitespace-token estimate after TTFT), same content,
     ended with `data: [DONE]`.
   - Teardown: `synap-cli stop server` sent SIGTERM (stopped pid cleanly) and
     the gateway was terminated by trap; zero new `hl-server`,
     `hl-runner` or `synap-gateway` processes remained after cleanup. An
     unrelated pre-existing `hl-runner` from another project was left
     untouched.
   - Unsupported architectures (`gemma3`, `phi3`, `mistral3`, `deepseek2`,
     non-GPT-2 `gemma4` tokenizer) stay fail-closed in `hl-server`.
2. **Kronos live PG E2E — VERIFIED (2026-12-31)** — `./scripts/verify_kronos_live.sh`
   (exit 0, `KRONOS_LIVE_RESULT: PASS`) ran `target/synap-kronos-e2e` built from
   `hl/storage/kronos_e2e.hl` against isolated `kronos --serve` (2.0.0) on an
   ephemeral port with temp data dir and throwaway random
   `KRONOS_ROOT_PASSWORD`. 8/8 checks PASS: `live_init_schema` 4/4,
   insert/fetch, `INSERT OR REPLACE` upsert (row count stays 1), ordered
   `fetch_turns` `[e2,e1,e0]`, accent-folded `search_verbatim` `[e0=4,e1=1]`
   with USER question excluded, duplicate PK SQLSTATE `23505`, missing ORDER BY
   column SQLSTATE `42703`. Timings: startup 60 ms, build 380 ms, e2e wall
   50 ms, instrumented e2e total 44,467 µs (init 12,384 / insert 2,055 / fetch
   2,899 / upsert 4,333 / ordered 3,432 / search 5,310 / duplicate 2,118 /
   order_by 2,980 µs). Teardown clean; pre-existing Kronos PID `1668444`
   untouched. Keep the DuckDB WAL adapter Python-side until a pure Helios
   DuckDB path exists (no DuckDB in `std::db`).
3. **Production graph storage** — pure `std::graph` is not viable at 2.04M
   decisions (quadratic edge insertion); keep Kùzu behind `libkuzu` FFI or
   adopt Kronos graph once `MATCH`/traversal/bitemporal support lands.
4. **Sensory runtime** — install/verify Kokoro, faster-whisper and TinyASR
   weights and build an effectful ONNX/audio bridge (tokenizer, mel/fbank
   features); until then all sensory routes must stay honest 503.
5. **MCP live driver — VERIFIED (2026-12-31)** — `hl/mcp/capabilities.hl` maps
   every registry tag (`core`, `reason`, `search`, `execute`, `delegate`,
   `diagnostics`, `workspace`, `write`, `git`, `vision`, `memory`, `code`) to
   valid `std::sandbox` capabilities (`pure`, `fs`, `net`, `sys`), fail-closed
   on unknown/wildcard/empty tags; `hl/mcp/main.hl` builds to
   `target/synap-mcp` (2,280,440 B), registers all 17 tools inside one open
   nano-jail and serves newline-delimited JSON-RPC 2.0 on stdin/stdout. Live
   piped stdio smoke: 7/7 checks PASS (exit 0, stderr empty; see section 3.6).
   Remaining: effectful execution behind the returned route JSON stays with
   the Python runtime until Blocker 6.
6. **Python runtime retirement** — `src/` still owns FastAPI live routes,
   graph mutations, web search keys, sensory engines and process supervision;
   remove it only after blockers 3, 4 and 6 close.

## 5. GO / NO-GO checklist

### Before merging `feat/helios-migration` into `main`

- [x] `./scripts/check_helios.sh --build` — 0 diagnostics, all 3 binaries built
- [x] `./scripts/verify_helios_e2e.sh` — exit 0, every assertion PASS
- [x] `helios test` total — 482 passed, 0 failed (>= 477)
- [x] No background gateway/mock process left after the script
- [x] Only allowed edit surfaces touched (`hl/gateway/{config,probes,main}.hl`,
      `hl/mcp/protocol.hl`, `scripts/verify_helios_e2e.sh`,
      `docs/architecture/HELIOS_CUTOVER_GATE.md`)
- [ ] Operator creates backup tag `v0.1-python` at the pre-merge Python baseline
- [ ] Operator merges `feat/helios-migration` into `main` (not done here)

### Before deleting or retiring `src/` Python runtime

- [x] Blocker 1 — live GPU `helios-infernus` E2E with supported GGUF and SSE
      (verified 2026-12-31: `qwen2.5-0.5b-instruct-q8_0.gguf` + Vulkan on RTX
      4060 Ti; 1,839 ms startup, 131.4 ms non-stream, SSE TTFT 14.3 ms /
      total 42.6 ms; see section 4)
- [x] Blocker 2 — live Kronos PG E2E with credentials and live-socket gate
      (verified 2026-12-31: `./scripts/verify_kronos_live.sh` exit 0, 8/8
      checks PASS; isolated `kronos --serve` ephemeral port + temp data dir +
      throwaway random password; 60 ms startup, 44,467 µs instrumented e2e;
      SQLSTATE `23505`/`42703` and `INSERT OR REPLACE` verified live; clean
      teardown; see sections 3.5 and 4)
- [ ] Blocker 3 — production graph decision (`libkuzu` FFI or Kronos graph)
- [ ] Blocker 4 — sensory weights + effectful ONNX/audio bridge
- [x] Blocker 5 — live MCP stdio driver + capability mapping
      (verified 2026-12-31: `./scripts/check_helios.sh --build` 0 diagnostics,
      `target/synap-mcp` 2,280,440 B; `helios test hl/mcp/capabilities.hl`
      5/5 passed; live piped stdio 7/7 PASS — `initialize` serverInfo,
      silent notification, `tools/list` 17 tools, pure `tools/call` without
      `-32001`, `-32700` malformed JSON, `-32602` unknown tool/invalid params,
      EOF exit 0; see section 3.6)
- [ ] Blocker 6 — Python fallback removal plan approved

**Verdict:** GO to merge the pure-Helios integration branch into `main` with a
`v0.1-python` backup tag. NO-GO to retire the Python runtime until blockers
3, 4 and 6 above are verified (Blockers 1, 2 and 5 are verified).
