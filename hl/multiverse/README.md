# Helios multiverse (Wave 3A)

Pure-Helios port of `src/multiverse/universe_branch.py` and
`src/multiverse/dead_end_propagation.py` for Helios v4.22.0. Every module is
effect-free and covered by pure `test_*` functions.

| Module | Contract |
| :--- | :--- |
| `universe_branch.hl` | `BranchForest` with branch metadata (`parent_universe_id`, `created_at`, `forked_at`), fork snapshots up to a fork point using child-scoped ids `{child}~{origin}`, idempotent retried forks that skip duplicate decision keys cleanly, cycle-safe lineage/descendant queries, `scratch_universe_id` generation that never collides with existing universe ids, and portable snapshot export. |
| `dead_end_propagation.hl` | Environment fingerprint (`SHA-256[:16]` over canonical `model/version/commit/hardware/os/tool_family` lines, order independent), durable/environmental classification, environmental-only staleness, 50% stale-environmental warning penalty scaling (durable keeps full weight), cross-universe filtering (`include_local` opt-in), zero-penalty informational gate, domain-token evidence gate, deterministic warning ordering and Zone 2 warning-block rendering. |

## Helios v4.22.0 findings

- **Cross-directory imports are rejected.** `import "../storage/..."` /
  `import "../retrieval/..."` fail with `import path ... escapes the project
  root`; storage dead-end/token helpers are mirrored locally with parity
  tests instead of imported.
- **`std::task` carries the `fs` effect law.** The nursery/channel API needs
  `with fs`; these modules have no concurrency surface and stay pure.
- **`std::crypto::sha256` is pure** and computes the environment fingerprint;
  `std::regex`/`std::text` provide the ASCII tokenization used by the domain
  evidence gate.

## Gaps

- No graph-store access: the caller supplies the candidate ids, origins and
  `DeadEndOrigin` rows; this module never reads or copies episodic turns.
- Revalidation/TTL writes and the rejected-decision graph mutation of
  `record_failure` stay with the storage adapter; only warning propagation and
  rendering are ported here.
