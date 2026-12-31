# Helios reasoning engines and ReAct runtime (Wave 4B)

Pure, effect-free ports of the Python reasoning engines and ReAct gateway
tool-call layer. Every module is self-contained (stdlib only) because parent
imports (`import "../..."`) are rejected by the Helios project-root rule.

## Modules

| Module | Contract | Invariants |
|---|---|---|
| `critic.hl` | Parses devil's-advocate JSON (`ALLOW`/`APPROVE`, `CHALLENGE`/`VETO`, `WARN`), normalizes risk, decides `ALLOW`/`WARN`/`VETO`, emits the objection directive. | Risk is clamped to `[0,1]` (0-10 scale rescaled); `CHALLENGE` at `>= 0.7` vetoes; malformed, empty or unknown verdicts fail closed (`VETO`). Divergence: the Python transport fails open on timeouts. |
| `mcts.hl` | UCT scoring, child selection, backpropagation, best-child selection, bounded expansion/rounds state machine, epistemic leaf score, `should_branch`, `branch_universe_id`. | Input node lists are never mutated; rewards clamp to `[0,1]`; node budget `<= 64`, round budget `<= 64`; expansion stops with `node_budget` or `max_rounds`. |
| `inner_dialogue.hl` | Registry of six approaches (`standard`, `socratic`, `hegelian`, `steelman`, `devil_advocate`, `first_principles`), role/phase planner, skeptic JSON parser, dead-end objection hook. | Unknown approach resolves to `standard`; standard runs the empiricist only when challenged; only `standard/EXECUTIVE` is a synthesis role; unparseable skeptic output defaults to `APPROVE`. |
| `curiosity.hl` | Epistemic gap detector, topic extraction, cue ids, seed harvesting, deduplication, priority ordering, bounded budget, next-doubt sprouting. | Keys are accent/whitespace-normalized; budget clamps to `[1,32]`; duplicate topics are skipped; priorities: boundary `0.8`, speculative `0.5`, next doubt `0.88`; next doubt requires `>= 13` chars. |
| `post_mortem.hl` | Heuristic schema, synthesis JSON parser, deterministic extraction (rectified errors, success runs, user corrections), merge/dedup, dead-end hooks, periodic scheduling. | Dedup key is `sha256(trigger|action)[:16]`; confidence clamps to `[0,1]`; refined duplicates fill empty fields and keep max confidence; substantive = non-empty lesson or action. |
| `guards.hl` | Anti-stall and anti-deflection detectors, blocker exemption, substantive-delivery rule, URL grounding, prompt-leak markers/shingles, minted credential identifiers, repeated tool-call loop detection, guard budgets. | Blocker reports are never stalls; answers `>= 120` words (or code `>= 80`) only flag pipeline stalls; URLs need `web_search`/`verify_source`; fabricated credential shapes absent from context are rejected. |
| `../gateway/react_parser.hl` | Strict JSON/tagged/bare/OpenAI tool-call parser, stream chunk accumulator, role/tool-call stripping, observation and telemetry JSON formatting. | Arguments normalize to canonical JSON; ids are `call_<name>_<sha256[:16]>`; parser is bounded (32 calls, 64 rounds); incomplete stream markup is withheld until complete. |
| `../gateway/react_runtime.hl` | Bounded ReAct turn state machine: iteration budget, safety valve, critic veto/exemptions, repeated-call loop guard, failure branching trigger, stall/deflection/fabrication/grounding guards, observation framing. | Transitions are pure; iterations clamp to `[1,20]` (default 10); veto and guard decisions advance or terminate deterministically; unknown critic verdicts fail closed; every terminal path sets `done` with a reason. |

## Helios v4.22.0 findings

- `helios test` discovers `fn test_*() -> Boolean`; non-void functions must use a
  single return style.
- Reserved identifiers hit in this wave: `role`, `end`, `fn`; struct fields and
  parameters must be renamed (`role_name`, `stop_index`, `fn_value`).
- Lists are reference values: mutating a list passed in mutates the caller. All
  transitions copy before mutating.
- `std::serde` decoded values must be re-encoded with `std::serde::json_encode`
  before being parsed as JSON text; `std::json` has no escape/array-length
  helpers, so JSON escaping is local and indices are probed with `std::serde::at`.
- `std::crypto::sha256` is pure and replaces Python `blake2b`/`hashlib` for
  deterministic ids.

## Known gaps

- No network, worker pool, MCP registry, graph storage, or SSE frames: the
  modules expose pure contracts; effects stay in the Python runtime/wrappers.
- `react_parser.hl` does not verify markdown links (needs network) and does not
  resolve dead URLs; `format_observation` accepts pre-serialized payload JSON.
- `react_runtime.hl` duplicates small guard predicates from `guards.hl` because
  parent imports are not permitted; keep both in sync when thresholds change.
- Prompt-leak detection is marker + 12-word shingle based and does not include
  the full system manifest text.
