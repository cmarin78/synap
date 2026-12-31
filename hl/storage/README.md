# Helios storage foundation (Wave 2A)

Pure-Helios (`hl/storage/*.hl`, no effects except the explicitly gated
`net`/`time` helpers) mirror of the Python storage contracts:

| Helios module | Python contract |
| :--- | :--- |
| `types.hl` | `src/storage/ports.py`, `episodic_log.py`, `kronos_wal.py`, `graph/*` row shapes |
| `text_fold.hl` | `episodic_log.py::fold_text`, `_like_pattern`; `kronos_wal.py::_translate_placeholders` |
| `kronos_wal.hl` | `episodic_log.py` schemas/statements; `kronos_wal.py` DSN, SQL builders and PG v3 adapter |
| `graph.hl` | `graph/activation.py`, `graph/penalty.py`, `graph/dead_ends.py`, `graph/constants.py`; `pipeline/hebbian_decay.py` |

## Contracts

- **`types.hl`** — typed records `EventRecord`, `EpochSummary`, `ConceptNode`,
  `CorrelationEdge`, `DeadEndRecord` (`kind`: `durable` | `environmental`,
  `env_fingerprint`), `ActivatedNode`, `UniverseRecord`. Every validator
  returns `Result<Boolean, Text>` and fails closed. `normalize_state`,
  `normalize_dead_end_kind`, `is_stale_dead_end` and
  `dead_end_confirmed_at` preserve the Python semantics.
- **`text_fold.hl`** — `fold_text` lowercases with Unicode-aware
  `std::text::to_lower` and folds Spanish/Latin-1 accents explicitly (Helios
  exposes no NFKD normalizer). `translate_placeholders` rewrites `?` to `$N`
  outside single-quoted literals and honours SQL `''` doubled quotes.
  `like_pattern` reproduces Python 3.7+ `re.escape(term).replace("%", ".*").replace("_", ".")`.
- **`kronos_wal.hl`** — `KRONOS_EVENTS_SCHEMA` / `KRONOS_EPOCH_SUMMARIES_SCHEMA`
  (plus `EVENTS_SCHEMA`, `EPOCH_SUMMARIES_SCHEMA`, `WAL_META_SCHEMA`,
  `NORM_CONTENT_MIGRATION`, `NORM_CONTENT_BACKFILL_KEY`), fail-closed
  `parse_dsn` / `validate_dsn` for `postgres://` and `postgresql://`,
  `normalize_backend` / `select_backend` with no DuckDB fallback, and
  parameterized SQL builders for every `EpisodicWAL` / `KronosEpisodicWAL`
  statement (`insert_event_sql`, `fetch_turns_sql`, `fetch_event_sql`,
  `search_verbatim_sql`, `fetch_by_turn_indices_sql`, epoch-summary builders,
  backfill builders). `pg_sql` translates builders to PostgreSQL placeholders.
  Live wrappers `live_exec`, `live_query`, `live_init_schema` use
  `std::db::pg_exec` / `pg_query` and return typed `Result<..., Text>`;
  `params_json_text` encodes parameter arrays.
- **`graph.hl`** — constants and pure helpers from `constants.py`,
  `penalty.py` (`clamp_penalty`, `reinforced_penalty`, `suppression`) and
  `dead_ends.py` (`classify_dead_end`, `effective_dead_end_penalty`,
  `evidence_decay_factor`, `dead_end_needs_revalidation`). `activate` runs the
  two-hop walk with `sqrt(deg)` normalisation, logistic update, dead-end
  terminal gate, `max_frontier` cap and deterministic score/id ordering;
  `activate_prepared` runs the walk over a prebuilt `std::graph` handle.
  `decay_edge` / `updated_weight` implement the Hebbian weight law
  `W * exp(-lambda * dt) + alpha * ln(1 + co_occurrences)` with clamp and
  prune threshold. `bench_2hop_synthetic(nodes, edges)` builds the synthetic
  graph and reports `build_ns` separately from traversal `elapsed_ns`/`elapsed_ms`.
  Dead-end scaling: durable is always 100%; stale environmental is 50% under
  `stale_aware`/`class_ttl` and on the `warning` surface (default `baseline`
  keeps raw weight on `activation`, matching `dead_ends.py` and the evaluated
  product policy).

## Helios capability check (installed `helios --version`: v4.24.0)

The Wave 10B target contract is v4.23.0; this workspace binary reports
**v4.24.0**. Checked with `helios doc std::<mod>` (the `helios_lookup` MCP tool
was not used).

### `std::db` — PostgreSQL v3 wire is present

- Signatures: `pg_exec(dsn, sql, params_json) -> Result<Integer, Text>`,
  `pg_query(dsn, sql, params_json) -> Result<Text, Text>`; effect `Net` only.
  `connect`/`execute`/`query` support SQLite and the simulator, not DuckDB.
- Wire: native Frontend/Backend Protocol v3.0 over TCP/TLS 1.3 (X25519MLKEM768),
  cleartext/MD5/SCRAM-SHA-256/trust auth, bounded frames; `postgresql://`
  aliases `postgres://`.
- Live check against `kronos --serve` (ephemeral port, temp data dir, built
  with `helios build` because `helios run` in this sandbox hits
  `ioctl(FIONBIO) = EPERM`): `live_init_schema` applied 4/4 statements,
  `live_exec(insert_event_sql(), ...)` returned 1 row, `live_query(fetch_event_sql(), ...)`
  returned `[{"id":"live-e1","universe_id":"live-u","turn_index":"0","role":"USER",...}]`.
  `params_json` is a JSON array; `pg_query` returns a JSON array of objects
  whose values are strings.
- Gap: no DuckDB adapter in `std::db`; the embedded relational engine is
  `std::sql` (fs effect, no PG wire). `std::parquet` is read-only
  (`read_schema`, `num_row_groups`, `read_row_group`, `for_each_row_group`);
  no Parquet writer.

### `std::graph` — pure but not scalable to the production graph

- Present: `create`, `add_node`, `add_edge`, `neighbors` (outgoing only on a
  directed graph), `edge_weight`, `out_degree`, `in_degree`, node/edge counts,
  `csr_from_edges`/`csr_bfs`/`csr_dijkstra`. No effects. No node properties,
  no persistence, no indexed adjacency.
- Measured with `bench_2hop_synthetic` and a direct build probe (native
  binaries, `std::datetime::monotonic_ns`):

| nodes | edges | build_ms | 2-hop traversal_ms |
| ---: | ---: | ---: | ---: |
| 100 | 400 | 46.43 | 3.92 |
| 500 | 2,000 | 1,254.11 | 21.51 |
| 1,000 | 4,000 | 5,208.31 | 46.76 |
| 2,000 | 8,000 | 22,934.72 | 96.69 |

  `std::graph::add_edge` is roughly quadratic in edge count (400 -> 2,000 ->
  8,000 edges: 46 ms -> 1.25 s -> 22.9 s), and `neighbors`/`edge_weight`/
  `out_degree` scans the handle (~0.32 ms at 400 edges, ~4.34 ms at 4,000
  edges per lookup query).

#### Recommendation for the 2.04M-Decision production graph

  Use **`std::ffi libkuzu`** (or keep the existing Kùzu engine behind the
  `GraphStore` port): `std::graph` rebuilds and scans whole-graph text handles
  with no persistence, properties or indexes, so the 2.04M-Decision production
  graph cannot be reconstructed per activation cycle. Use **`std::graph +
  Kronos`** where the graph is bounded or frontier-scoped (the pure activation
  walk in this module, synthetic benchmarks, small subgraphs) and for the
  Kronos WAL/schema/query layer (`kronos_wal.hl`). The Kronos PG v3 path is
  viable; the Kùzu replacement is not.

## Verification

```bash
./scripts/check_helios.sh
helios test hl/storage/types.hl
helios test hl/storage/text_fold.hl
helios test hl/storage/kronos_wal.hl
helios test hl/storage/graph.hl
```

## Live Kronos PG v3 smoke (Wave 10B)

```bash
./scripts/verify_kronos_live.sh
```

Builds `hl/storage/kronos_e2e.hl` into `target/synap-kronos-e2e`, starts an
isolated `kronos --serve` on an ephemeral localhost port (temporary
`--data-dir`, private `--socket`/`--local-port`, throwaway random
`KRONOS_ROOT_PASSWORD`), sets `HELIOS_HTTP_ALLOW_LIVE=1` and asserts:

- `live_init_schema` applies 4/4 statements;
- `insert` + `fetch_event` round-trip;
- `INSERT OR REPLACE` epoch-summary upsert replaces the row (count stays 1);
- ordered `fetch_turns` query (`ORDER BY turn_index DESC`, column in `SELECT`);
- `search_verbatim` accent-folded LIKE patterns (`exclude_questions=true`,
  3x priority / 1x secondary weights, USER question excluded);
- duplicate `events.id` fails closed with SQLSTATE `23505`;
- `ORDER BY turn_index` without `turn_index` in `SELECT` fails closed with
  SQLSTATE `42703`.

It prints a JSON document with every check and per-operation timings in µs,
traps `EXIT`/`INT`/`TERM`, terminates only the daemon it started (keyed by its
unique temporary data dir), and removes the temporary directory.
