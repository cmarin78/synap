# Cross-Stack Handoff: `helios-infernus`, Kronos DB, and TinyASR

Verified reference notes for the pure-Helios Synap migration (`feat/helios-migration`), shared from the `helios-infernus` / Kronos audit session (2026-12-31).

## 1. `helios-infernus` (`main` @ `857dade`)

- **Supported GGUF architectures:** `qwen2`, `qwen3moe`, `qwen35`, `gemma4`, `llama` (Meta Llama 3.1/3.2/3.3 + Mistral 7B / Nemo 12B / Small 24B / Devstral 24B; `q_dim != n_embd` supported; NORM->NEOX RoPE row permutation at upload).
- **Still fail-closed / unsupported:** `gemma3`, `phi3`, `mistral3`, `deepseek2`, dedicated Mistral Tekken pre-tokenizer, and non-GPT-2 `gemma4` tokenizer in `hl-server` (blocks `gemma-4-12b-it` / `26B-A4B` in the Chat UI until fixed).
- **Server contract (`hl/server.hl`):**
  - True chunked SSE streaming on `POST /v1/chat/completions` and `POST /v1/completions` (no `Content-Length`, `Transfer-Encoding: chunked`, end-to-end compatible with `synap-gateway`).
  - Resident KV prefix cache (`cached_tokens` + `llamacpp:prompt_tokens_cached_total`).
  - Endpoints: `/health`, `/stats`, `/props`, `/slots`, `/metrics`, `/v1/models`.
  - Flags: `--kv-dtype f16|q8_0`, `--max-tokens` cap `8192` (`-1` uses server cap), `--draft` / `--draft-k` / `--draft-device`, `--lookup` / `--lookup-k` / `--lookup-n`, `--split-device` / `--split-layer`, `--chat-template auto|chatml|llama3|mistral`.
- **Key verified speeds (RTX 4060 Ti 16 GB + RX 6700 XT 12 GB, `DPM auto`):**
  - `Qwen2.5-7B + 0.5B` (`k=6`): `164.5 tok/s` (`2.82x` CUDA 12.8)
  - `Qwen2.5-14B + 0.5B` (`k=6`): `88.7 tok/s` (`2.94x` CUDA 12.8)
  - `Qwen3-30B-A3B` (`40/8`): `80.7 tok/s` (`1.10x` CUDA 12.8)
  - `gemma-4-26B-A4B`: `51.5 tok/s` (`DPM auto`) / `52.65 tok/s` (`DPM high`)
  - `Qwen3.5-9B`: `48.8 tok/s` (`1.02x` CUDA 12.8)
  - `Llama-3.2-1B-Instruct-Q4_K_M`: `278.8–282.8 tok/s` (`32/32` greedy ID parity vs `llama.cpp b12284`)
  - `Qwen2.5-14B @ 64k` (`q8_0` KV): fits on a single 16 GB RTX 4060 Ti with verbatim recall.
- **Known gap:** `prefill` is still `12–14x` behind `cuBLAS` (pending `VK_KHR_cooperative_matrix`).

## 2. Phase 30+ Roadmap & Synap Semantic-Locality Contract

- **Phase 30 (dispatched):** Tiered MoE Expert Cache (per-layer VRAM LRU + mmap/RAM backing, `--expert-cache-slots <N>`) for `qwen3moe`, targeting `Qwen3-30B-A3B` on a single 16 GB RTX 4060 Ti.
- **Next levers:** 1-layer-ahead router prefetch fused with speculative decoding (`--lookup` / `--draft`), dual-GPU heterogeneous LRU cache (NVIDIA + AMD), and `VK_KHR_cooperative_matrix` prefill.
- **Why this matters for Synap:** selective memory retrieval in Synap is not only a context-window win — keeping prompts semantically focused raises **expert cache hit rate** in tiered MoE inference, turning directly into higher `tok/s`.

## 3. Kronos DB (`main` @ `38e9540`, PQC seal `ad3e378f...dfb10`)

Verified during Slice 6 (`59e48d0`, `EpisodicWAL` cutover) against live `bin/kronos --serve`:

- **Auth / launch:** requires `HELIOS_HTTP_ALLOW_LIVE=1` and `KRONOS_ROOT_PASSWORD=<pwd>` (`postgresql://root:<pwd>@127.0.0.1:<port>/kronos` or `/defaultdb`).
- **Projection rule:** every column referenced in `ORDER BY` (e.g. `turn_index`, `match_hits`) MUST appear in the `SELECT` list; otherwise Kronos returns SQLSTATE `42703`.
- **Upsert bug workaround:** `INSERT ... ON CONFLICT (id) DO UPDATE SET ... = $n` fails with `asyncpg.DataError` (trailing update parameters typed as `TEXT`, e.g. `$10: expected str, got int`). Use `INSERT OR REPLACE INTO ... VALUES ($1..$n)` (verified live to replace all columns and keep count unchanged).
- **Primary key enforcement:** duplicate `events.id` (`VARCHAR PRIMARY KEY`) rejects cleanly with SQLSTATE `23505` (`UniqueViolationError`).
- **Latency snapshot (1,000 rows, avg µs/op, `VmRSS ~18.5 MB`):**
  - `append_event`: `466.2` DuckDB vs `585.9` Kronos
  - `fetch_event`: `301.0` DuckDB vs `425.2` Kronos
  - `fetch_turns(limit=50)`: `892.6` DuckDB vs `2,263.3` Kronos
  - `search_verbatim`: `1,913.5` DuckDB vs `6,655.6` Kronos
- **Note on 10k-row ordered filter:** `SELECT id, turn_index FROM events WHERE universe_id = $1 ORDER BY turn_index DESC LIMIT 50` hits `0.687 ms p50 / 0.828 ms p95` (beating DuckDB's `1.170 / 1.625 ms`) with exact 50-row ID parity.
- **Venv note:** `light-reasoning/.venv` does not have `asyncpg` installed yet (`pip install asyncpg` required for Python Kronos adapter/tests).
- **Vector / Graph status:** Kronos vector is `READY FOR SHADOW PARITY` (`Recall@10 = 0.996` vs USearch default `0.621`, `1.857 ms p50` at 10k); Kùzu remains recommended for graph until Kronos adds `MATCH`/traversal/bitemporal queries.

## 4. Voice STT Candidate (`TelegramMessenger/TinyASR`)

- Candidate offline replacement for `faster-whisper` (`tiny`, CPU) in `src/sensory/audio_engine.py`.
- INT4 Zipformer/Zapformer models at **30–38 MiB per language pack**, 75 languages, punctuation/capitalization/word timestamps, pairs with `tinylid` + Silero VAD.
- Rust/C API + WASM + community ONNX/GGUF ports — stays completely off-GPU, leaving 100% of VRAM for `helios-infernus`.
