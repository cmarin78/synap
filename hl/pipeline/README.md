# Helios episodic pipeline (Wave 3A)

Pure-Helios port of `src/pipeline/*.py` for Helios v4.22.0. Every module is
effect-free and covered by pure `test_*` functions.

| Module | Contract |
| :--- | :--- |
| `unit_of_work.hl` | Staged transactional batch (`events`, `concepts`, `edges`, `dead_ends`) with deterministic `OPEN -> WAL_DURABLE -> COMMITTED` transitions, `OPEN/WAL_DURABLE -> ROLLED_BACK`, idempotent duplicate event ids and fail-closed record validation. |
| `eviction_monitor.hl` | Heuristic token counter (`[A-Za-z0-9_]+` costs `ceil(len/4)`, punctuation 1), default Zone 3 budget `17_664`, FIFO eviction with an immutable prefix that is never evicted, and merged evicted `EvictionRange`s. Reports `over_budget` when only immutable turns remain. |
| `hebbian_decay.hl` | Batch decay/prune runner: `W' = W*exp(-lambda*dt) + alpha*ln(1+N)`, reinforcement gated by a per-universe `co_occurrences` baseline, prune below `0.01`, clamp to `[0.01, 1.0]`, and per-universe baseline isolation. |
| `triple_extractor.hl` | Deterministic extraction prompt (required or SHA-256-derived `task_id`, JSON escaping, schema with concept/decision/relation/dead-end enums) and strict JSON response parser: snake_case ids, range checks, duplicate ids and malformed items reported as explicit problems (zero silent drops). |
| `async_worker.hl` | Pure decoupled queue state machine: WAL write first (idempotent `{universe}:{turn_id}` event ids), then bounded extraction queue; saturation drops the oldest batch and increments `batches_dropped` while all turns stay durable in the WAL; one-retry worker accounting and persistence-failure counters. |

## Helios v4.22.0 findings

- **Cross-directory imports are rejected.** `import "../storage/types.hl"` from
  `hl/pipeline/` fails with `import path ... escapes the project root` (the
  project root of a checked file is its own directory). The storage contracts
  (`types`, `graph` decay/prune law, `text_fold`) are therefore mirrored
  locally instead of imported; parity tests cover the same formulas.
- **`std::task` carries the `fs` effect law.** `helios doc std::task` lists the
  nursery/channel API, and the contract maps the whole module to `["fs"]`;
  `nursery_open`, `spawn`, `complete` and `channel_new/send/recv/close` all
  require `with fs` (verified with `helios check`). A pure `test_*` cannot use
  it, so `async_worker.hl` models the queue as a pure state machine; the
  thread/channel adapter belongs to an effectful layer.
- **`std::json` has no array-length or escaping API.** `get(path)` supports
  nested keys and `concepts[0]` indices, `get_number`/`get_bool` discriminate
  scalar types, and `is_valid` validates the document. The parser probes
  indexed paths up to `MAX_ARRAY_ITEMS` (explicit error above 256 items, never
  truncation) and escapes strings locally.
- **`std::crypto::sha256` is pure** and supplies WAL content hashes and
  deterministic task ids. `std::text::length`/`slice` use byte indices, so
  char loops guard empty fragments; identifiers `role`, `end` and `show` are
  reserved keywords.

## Gaps

- No live DuckDB/Kuzu/thread integration: the modules return pure transition
  results/plans; the caller applies WAL, graph and vector writes.
- `triple_extractor.hl` implements the prompt builder and strict validator, not
  the Python offline heuristic extractor or the HTTP worker transport.
- The eviction token counter follows the ASCII Python pattern; non-ASCII text
  is not normalized.
