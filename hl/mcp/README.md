# hl/mcp — pure Helios MCP tool layer

Port of the Synap MCP server contracts (`src/mcp/registry.py`,
`src/mcp/tools/web_search.py`, `src/mcp/tools/host_cli.py`) to Helios v4.23.0,
plus the standalone pure-Helios MCP stdio server binary `target/synap-mcp`.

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
- `capabilities.hl` — fail-closed mapping from every Synap registry capability
  tag to a valid `std::sandbox::jail_create` capability (`pure`, `fs`, `net`,
  `io`, `sys`). Unknown, empty, uppercase or wildcard tags return `Error(...)`.
  Pure tests cover all 17 registry tools (26 tags, zero unknown), least
  privilege and rejection of invalid capability strings.
- `main.hl` — `target/synap-mcp` native binary. Registers all 17 tools from
  `registry::builtin_registry()` with mapped `required_cap` inside one open
  nano-jail (`std::sandbox::jail_create` / `jail_close`), serves
  newline-delimited JSON-RPC 2.0 on stdin/stdout via `std::mcp`, suppresses
  notification output, answers malformed JSON with `-32700`, and closes the
  jail on EOF with exit code 0. No debug noise on stdout.
- `registry.hl` — typed `ToolDescriptor` catalogue in the exact src order
  (16 builtins) plus the pure-Helios `orchestra_sandbox` descriptor (rootless
  zero-daemon OCI via `Helios-Orchestra`) alongside the legacy
  `docker_sandbox` alias (17 total), capability detection (same accent-free keyword vocabulary),
  deterministic `select_tools` scoring with core fallback
  (`web_search`, `workspace_query`, `record_dead_end`), pure `dispatch`
  returning `Result<Text, Text>` (canonical route JSON after required-argument,
  `host_cli` and `web_search` validation), and `register_in_mcp` for
  `std::mcp::tool_register`.

## Capability mapping (`capabilities.hl`)

`std::sandbox::jail_create` accepts only comma-separated `pure`, `fs`, `net`,
`io`, `sys`; any unknown token rejects the whole jail. Mapping (least
privilege; no wildcards):

| Synap tag | Sandbox capability | Reason |
| :--- | :--- | :--- |
| `core` | `pure` | Registry fallback for tagless tools |
| `reason` | `pure` | Cognitive reasoning, no side effects |
| `search` | `net` | Web search / URL verification |
| `execute` | `sys` | Host command execution |
| `delegate` | `sys` | Subagent spawn |
| `diagnostics` | `sys` | Host process/system probes |
| `workspace` | `fs` | Workspace files and datasets |
| `write` | `fs` | File creation/overwrite |
| `git` | `fs` | Repository inspection/clone target |
| `vision` | `fs` | Local image read (OCR) |
| `memory` | `fs` | Dead-end persistence |
| `code` | `fs` | Code files/artifacts |

The server-wide jail receives the union of all mapped tool capabilities plus
the `pure` baseline: `pure,net,sys,fs` (no wildcard, no `io` grant). Each tool
is registered with its highest-privilege mapped capability as `required_cap`
(so `workspace_exec`, tagged `workspace,execute,code`, requires `sys`); a
tagless tool falls back to `core` → `pure`.

## Helios v4.23.0 findings

- `std::mcp` exposes `server_create`, `tool_register`, `resource_register`,
  `handle_request`, `audit_log`, `serve_stdio`. `handle_request` validates the
  envelope itself: malformed JSON -> `-32700`, non-2.0 / batch / missing
  method -> `-32600`, notification (no `id`) -> `""`, initialize -> result
  with `serverInfo`; unknown tool / missing required schema field -> `-32602`.
  Dispatched methods require an open nano-jail handle holding the tool's
  registered `required_cap` (a closed jail or missing capability answers
  `-32001`).
- `std::sandbox::jail_create` accepts exactly `pure`, `fs`, `net`, `io`, `sys`
  (trimmed, comma-separated); any unknown capability name rejects the jail.
  `pure` is always held. `hl/mcp/capabilities.hl` maps registry tags before
  launch so the jail opens fail-closed.
- `std::serde` values are tagged handles; embedding raw JSON text into
  `std::serde::object` fails (`is not the tag of a value`). Decode with
  `std::serde::json_decode` or build with `std::serde::text/integer/object`.
- `std::regex` supports `\b`, `\s+`, anchors, `is_match`, `find` and
  `replace(pattern, text, replacement)`; it is Rust-regex style (no lookahead).
- `std::http::url_encode` is pure and usable without a `with http` effect;
  query strings use `%20` for spaces.
- `std::text::length` counts UTF-8 bytes; `std::text::to_lower` does not fold
  accents, so `fold_text` replaces Latin accents explicitly before tokenizing.
- `std::filesystem` is deliberately unused here (`main.hl` only reads stdin via
  `std::io`, opens/closes the nano-jail and prints JSON-RPC replies).

## Stdio smoke test

```console
$ stat -c '%s' target/synap-mcp
2280440
$ printf '%s\n' \
    '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"smoke","version":"1"}}}' \
    '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
    '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' \
    '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"deep_reasoning","arguments":{"problem":"why is the sky blue"}}}' \
    'not valid json' \
    '{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"does_not_exist","arguments":{}}}' \
    '{"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"deep_reasoning","arguments":{}}}' \
  | target/synap-mcp
```

Result: 6 stdout lines for 7 inputs (notification silent), `initialize`
returns `serverInfo: {"name":"synap-mcp","version":"0.1.0"}`, `tools/list`
returns 17 tools, `deep_reasoning` succeeds with `capability: "pure"` and no
`-32001`, malformed JSON returns `-32700`, unknown tool and missing required
argument return `-32602`, and EOF exits 0.

## Gaps

- No live HTTP execution, subprocess execution or effectful tool execution;
  `synap-mcp` validates, gates through the nano-jail and returns the canonical
  route JSON for an effectful layer.
- Registry schemas contain required string properties only; full per-field
  descriptions remain in `src/mcp/tools/*.py`.
- `host_cli` rejects quoted arguments and is stricter than the Python shlex
  parser; commands are intended for argv execution, not a shell.
