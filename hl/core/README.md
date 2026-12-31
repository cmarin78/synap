# Helios core context & session (Wave 3B)

Pure-Helios port of Synap's prompt fragments, 4-zone context assembler,
ephemeral micro-agent registry and read-only turn preparation:

| Helios module | Python source |
| :--- | :--- |
| `prompt_fragments.hl` | `src/inference/prompt_fragments.py`, temporal anchor helpers from `src/core/session.py` |
| `context_assembler.hl` | `src/inference/context_assembler.py` |
| `micro_agents.hl` | `src/core/micro_agents.py`, role prompts from `src/reasoning/inner_dialogue.py` and `src/mcp/tools/spawn_subagent.py` |
| `session.hl` | fast path and post-turn planning of `src/core/session.py` |

## Four-zone invariants

| Zone | Marker | Budget | Invariant |
| :--- | :--- | ---: | :--- |
| Z1 immutable prefix | `#<<<ZONE1_IMMUTABLE_PREFIX>>>` | 2,048 | Pure function of the manifest; byte-identical across turns. |
| Z2 activated subgraph | `#<<<ZONE2_ACTIVATED_SUBGRAPH>>>` | 8,192 | Deterministic `(hops, -score, id)` ordering; procedural heuristics and `⚠️ KNOWN DEAD-ENDS` block are rendered before the table. Trailing rows are dropped deterministically under budget pressure. |
| Z3 rolling buffer | `#<<<ZONE3_ROLLING_BUFFER>>>` | 17,664 (minus prompt reserve) | Chronological, ordinal-indexed user turns (`[USER q=N]`). Semantically focused by `rerank_turns`: up to 50 turns keep full history; above 50, the 30 most recent plus 20 lexically most relevant older turns are kept in chronological order. |
| Z4 user prompt | `#<<<ZONE4_USER_PROMPT>>>` | prompt reserve (2,048) | Truncated deterministically when it exceeds the remaining slice. |

Total working budget: `2,048 + 8,192 + 17,664 + 4,096 = 32,000`, with a
27,904-token input envelope and 4,096 tokens of generation headroom.
`validate_budget` fails closed when the strict input budget is exceeded.

**Prefix-cache invariance.** `render_prefix` is a pure function of the
manifest and `assemble_context` emits zones in the order `Z1, Z3, Z2, Z4`:
the immutable prefix and the stable chronological buffer stay at the front
of the prompt while dynamic Z2 retrieval changes. `prefix_digest` is the
SHA-256 of the extracted Zone 1 text via `std::crypto::sha256`; the test
`test_prefix_invariance_across_zones_2_3_4` changes Z2/Z3/Z4 simultaneously
and asserts byte-identical Zone 1 and identical digest.

`prepare_turn` is read-only: it strips the gateway temporal anchor for the
semantic query, focuses the buffer, assembles the four zones, validates the
budget and returns source provenance metadata (prefix digest, per-source
counts and digests). Failures return `Error`; nothing is persisted.
`plan_post_turn` is the pure description of the asynchronous post-turn
mutations (`record_turn`, `dispatch_evicted`, `maybe_consolidate`,
`sync_vector_index`) and leaves its input buffer untouched.

## Helios v4.22.0 findings

- **Parent imports are rejected.** Every `import "../storage/..."` /
  `../retrieval/...` fails with `import path ... escapes the project root`
  (also with `helios.toml` and `--manifest`). Sibling and downward imports
  (`./...`) work. `hl/core/*` is therefore self-contained inside `hl/core`
  and mirrors the small pure contracts it needs from `hl/storage/types.hl`
  (states), `hl/storage/graph.hl` (`DEFAULT_MAX_HOPS`), `hl/retrieval/stack.hl`
  (`default_rrf_k`) and `hl/inference/config.hl` (`ctx` / `max_tokens`).
- **`std::agent` guardrails (pure, in-process).**
  `agent_guard_check(text, redact_pii) -> Text` returns JSON
  `{"safe": bool, "injection_detected": bool, "pii_redacted": int,
  "sanitized": "...", "reasons": [...]}`. `micro_agents.hl` parses it with
  `std::json::get_bool` / `get_number` / `get` and fails closed: an
  unparseable answer is treated as unsafe. Injection prompts are refused
  before building the ChatML prompt; PII is replaced with `[REDACTED_PII]`.
- **`std::agent` handles.** `agent_create(name, model, max_tokens, max_steps)
  -> Integer` allocates an in-process agent handle; it is pure and returns
  sequential handles (1, 2, ...). `allocate_agent_handle` validates the
  micro-agent budget (tokens/steps/timeout/temperature) before creating it.
- **`std::crypto::sha256(text) -> Text`** is pure and used for Zone 1 and
  provenance digests.
- **`std::datetime`** exposes `parse_iso8601` / `format_iso8601`; temporal
  anchors are formatted deterministically from calendar fields (weekday and
  month names are explicit, avoiding locale drift).
- **`std::text::from_real`** does not format fixed decimals (`0.5`, `2`), so
  `context_assembler.hl::format_fixed` rounds/pads explicitly for 2- and
  3-decimal zone fields.
- **`std::agent::agent_create`** has no destroy/release rule in v4.22.0; the
  handle is only allocated during explicit calls/tests.

## Checks

```bash
./scripts/check_helios.sh
helios test hl/core/prompt_fragments.hl
helios test hl/core/context_assembler.hl
helios test hl/core/micro_agents.hl
helios test hl/core/session.hl
```

Current test totals: 8 (`prompt_fragments`), 15 (`context_assembler`),
7 (`micro_agents`), 6 (`session`) — 36 tests.
