# Helios-Infernus inference bridge

Pure-Helios configuration, HTTP client and launch helpers for running
`helios-infernus` (`hl-server`) as the default Synap inference backend in place
of `llama-server`.

## Modules

- `config.hl` — typed `InferenceConfig` loaded from the environment, with URL
  normalization and fail-closed validation.
- `client.hl` — `Result<Text, Text>` HTTP helpers for every Infernus endpoint,
  JSON payload builders, Prometheus cached-token parsing and true chunked SSE
  streaming via `std::http::request_stream_*`.
- `supervisor.hl` — exact `hl-server` argv construction and a read-only
  readiness probe (`with net, sys`). It never spawns or kills processes.

## Environment variables

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `SYNAP_INFERENCE_BACKEND` | `infernus` | Backend selector: `infernus` or `llamacpp` |
| `SYNAP_INFERNUS_URL` | falls back to `SYNAP_GPU_MASTER_URL` | Infernus base URL |
| `SYNAP_GPU_MASTER_URL` | `http://127.0.0.1:8081` | Legacy fallback for the Infernus base URL |
| `SYNAP_CPU_WORKER_URL` | `http://127.0.0.1:8082` | CPU worker base URL |
| `SYNAP_INFERNUS_BIN` | `hl-server` | `hl-server` executable used in argv |
| `SYNAP_MAIN_MODEL` | `Qwen2.5-14B-Instruct-Q4_K_M` | Main model id/path |
| `SYNAP_WORKER_MODEL` | `qwen2.5-3b-instruct-q8_0` | Worker model id/path |
| `SYNAP_INFERNUS_CTX` | `16384` | Context size (`16..=65536`) |
| `SYNAP_INFERNUS_MAX_TOKENS` | `8192` | Max tokens cap (`1..=8192`) |

Trailing slashes are stripped from every URL. Unknown backends, empty URLs and
out-of-range or non-numeric integers return a typed `Error`.

## Infernus parity endpoints

| Method | Path | Client helper |
| :--- | :--- | :--- |
| `GET` | `/health` | `client::health_check` |
| `GET` | `/v1/models` | `client::list_models` |
| `GET` | `/slots` | `client::get_slots` |
| `GET` | `/props` | `client::get_props` |
| `GET` | `/stats` | `client::get_stats` |
| `GET` | `/metrics` | `client::get_cached_tokens_metric` (`llamacpp:prompt_tokens_cached_total`) |
| `POST` | `/v1/chat/completions` | `client::chat_completion_json`, `client::chat_completion_stream` |
| `POST` | `/v1/completions` | `client::completion_json`, `client::completion_stream` |

Streaming responses use chunked transfer (`Transfer-Encoding: chunked`) through
`std::http::request_stream_open`, `std::http::request_stream_read` and
`std::http::request_stream_close`; the KV prefix cache is exercised by the
unchanged Infernus server.

## Checks

```bash
./scripts/check_helios.sh
helios test hl/inference/config.hl
helios test hl/inference/client.hl
helios test hl/inference/supervisor.hl
```
