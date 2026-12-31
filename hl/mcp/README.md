# hl/mcp — pure Helios MCP tool layer

Port of the Synap MCP server contracts (`src/mcp/registry.py`,
`src/mcp/tools/web_search.py`, `src/mcp/tools/host_cli.py`) to Helios v4.22.0.

## Modules

- `protocol.hl` — JSON-RPC 2.0 builders and strict parsers (`RpcRequest`,
  `RpcResponse`, `RpcError`), plus the `std::mcp` bridge
  (`mcp_server_create`, `mcp_tool_register`, `mcp_resource_register`,
  `mcp_handle_request`, `mcp_audit_log`). Builders take `std::serde` value
  handles, never raw JSON text. Rejects non-2.0 envelopes, batches, missing or
  empty methods, non-string/number/null ids and scalar params with `-32600`;
  malformed JSON yields `-32700`; notifications omit `params`/`id` and are
  answered with `""`.
- `web_search.hl` — provider chain selection (`auto`: brave -> tavily ->
  langsearch -> searxng), explicit-provider notes, request builders for
  SearXNG/Brave/Tavily/LangSearch, pool and chain-budget bounds, relevance
  gate (`distinctive_terms` / `has_distinctive_overlap`) and `providers_tried`
  observability (`empty`/`irrelevant`/`selected`/`error`/`skipped`). No
  network effects.
- `host_cli.hl` — allowlist validator for the 27 diagnostic binaries and the
  blocked-pattern list of `src/mcp/tools/host_cli.py`, plus strict rejection of
  shell metacharacters, quotes, path traversal (`..`), non-whitelisted
  binaries and dangerous flags (`python -c/-m`, `git -c/--exec*/--output`,
  mutating git branch/tag/remote verbs, `curl` output/upload/POST/delete
  flags, mutating `docker`/`ip` verbs, `env` arguments, non-numeric `sleep`).
  `helios-orchestra` is allowlisted for read-only subcommands only (`ps`,
  `inspect`, `logs`, `logs-view`, `validate`, `plan`, `volume-ls`,
  `volume-inspect`, `net-ifaces`, `image-parse`, `ui-status`); mutating
  subcommands (`up`, `down`, `create`, `start`, `stop`, `rm`, `exec`, `pull`,
  `volume-create`, `volume-rm`, `docker-sock`, `ui-start`, `ui-stop`) are
  rejected with explicit fail-closed messages. Legacy `docker` read-only
  validation stays intact. Zero execution in tests.
- `registry.hl` — typed `ToolDescriptor` catalogue in the exact src order
  (16 builtins) plus the pure-Helios `orchestra_sandbox` descriptor (rootless
  zero-daemon OCI via `Helios-Orchestra`) alongside the legacy
  `docker_sandbox` alias (17 total), capability detection (same accent-free keyword vocabulary),
  deterministic `select_tools` scoring with core fallback
  (`web_search`, `workspace_query`, `record_dead_end`), pure `dispatch`
  returning `Result<Text, Text>` (canonical route JSON after required-argument,
  `host_cli` and `web_search` validation), and `register_in_mcp` for
  `std::mcp::tool_register`.

## Helios v4.22.0 findings

- `std::mcp` exposes `server_create`, `tool_register`, `resource_register`,
  `handle_request`, `audit_log`, `serve_stdio`. `handle_request` validates the
  envelope itself: malformed JSON -> `-32700`, non-2.0 / batch / missing
  method -> `-32600`, notification (no `id`) -> `""`. Dispatched methods
  require an open nano-jail handle; a closed handle answers `-32001`, and
  `std::mcp` exposes no rule to open a jail, so tests cover envelope parity
  plus a closed-jail `-32001` path only.
- `std::serde` values are tagged handles; embedding raw JSON text into
  `std::serde::object` fails (`is not the tag of a value`). Decode with
  `std::serde::json_decode` or build with `std::serde::text/integer/object`.
- `std::regex` supports `\b`, `\s+`, anchors, `is_match`, `find` and
  `replace(pattern, text, replacement)`; it is Rust-regex style (no lookahead).
- `std::http::url_encode` is pure and usable without a `with http` effect;
  query strings use `%20` for spaces.
- `std::text::length` counts UTF-8 bytes; `std::text::to_lower` does not fold
  accents, so `fold_text` replaces Latin accents explicitly before tokenizing.
- `std::filesystem` is deliberately unused here (all modules are pure).

## Gaps

- No live HTTP execution, subprocess execution or MCP stdio loop; these
  modules produce the validated request/route contracts for an effectful
  driver.
- Registry schemas contain required string properties only; full per-field
  descriptions remain in `src/mcp/tools/*.py`.
- `host_cli` rejects quoted arguments and is stricter than the Python shlex
  parser; commands are intended for argv execution, not a shell.
