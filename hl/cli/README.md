# Pure-Helios CLI (Wave 5A)

Thin pure-Helios port of the Synap CLI argument parser, slash-command grammar,
cluster status formatter, agent TUI renderers and a minimal binary entry.
Target: Helios v4.23.0. All imports are downward siblings under `hl/cli/`, so
the directory is self-contained.

## Modules

- `args.hl` — strict `Result<CliArgs, Text>` parser for commands, targets and
  flags. Pure; covered by `test_*`.
- `slash.hl` — slash-command parsing/validation, aliases, dialectic
  `--approach`, and autocomplete candidate lookup. Pure; covered by `test_*`.
- `status.hl` — structured `ClusterStatus` model for GPU Master / Infernus,
  CPU Worker Pool, Gateway, SearXNG, Kronos Storage and Docker Sandbox, plus
  deterministic text and JSON formatters. Pure; covered by `test_*`.
- `tui.hl` — pure `std::term` frame builders for the agent TUI: status
  dashboard, chat turn, diff panel and critic modal. No raw-mode side effects;
  covered by `test_*`.
- `main.hl` — binary entry dispatching `help`, `status`, `status --tui`,
  `tui` preview and `graph stats`.

## Commands

Top-level commands: `start`, `stop`, `restart`, `status`, `tui`, `chat`,
`graph`, `session`, `server`, `help`.

Targets: `all`, `gateway`, `server`, `worker` (validated for
`start`/`stop`/`restart`).

Actions: `graph [stats|dead-ends|audit|history|revalidate]`,
`session [list|fork]`, `server [start|stop|status]`.

Flags: `--simulated` (chat), `-m`/`--message <text>` (chat), `--universe <id>`
(chat/session), `--limit <positive int>` (graph), `--json`, `--tui` (status),
`--theme <dark|light|mono>` (status/tui), `--help`/`-h`.

The Wave 5A binary implements `help`, `status` (text, `--json` or `--tui`),
`tui` (one-shot dashboard preview) and `graph stats` (gateway-backed,
read-only, or `--json`). `status` probes are read-only and degrade to `OFFLINE`
when a service does not answer; Docker is detected by the presence of
`/var/run/docker.sock`. No process is started, stopped or killed.

## Agent TUI

`status --tui` renders the live cluster dashboard with Helios v4.23.0
`std::term`: `term_enter_raw` is attempted first, the frame built by
`tui::render_status_dashboard` is written with `term_write_raw`, and
`term_exit_raw` always runs before exit so the terminal is never left in raw
mode. When stdin/stdout are not a TTY, `term_enter_raw` fails closed and
`status --tui` falls back to the plain `status::format_text` output. Plain
`status`, `status --json`, `graph stats --json` and `--help` are unchanged.

`tui` previews the same dashboard frame once (no raw mode) and honours
`--theme`. `--theme` accepts `dark` (default), `light` or `mono`; unknown
themes are rejected by the parser.

`tui.hl` uses these `std::term` primitives:

- Status dashboard: `term_box_rounded`, `term_table`, `term_gauge` (online
  ratio), `term_sparkline` (TTFT history), `term_tabs`, `term_status_bar`,
  `term_theme_style`, `term_frame_sync`.
- Chat turn: `term_markdown`, `term_tool_card`, `term_spinner_frame`,
  `term_progress_bar`.
- Diff panel: `term_diff_view`.
- Critic modal: `term_modal` (plus a themed key hint).

## Slash grammar

Supported commands and aliases: `/goal <objective>`, `/think <problem>`,
`/think:deep <problem>`, `/dialectic [--approach <name>] <problem>`
(approaches: `standard`, `socratic`, `hegelian`, `steelman`,
`devil_advocate`), `/curiosity [status|harvest|explore [cue]]`,
`/dream [status|cycle]`, `/command <diagnostic command>`,
`/reflect`, `/fork <new-universe-id> [name]`, `/stats`, `/warnings`,
`/help` (`/?`), `/exit` (`/quit`, optional `--drop`), `/clear`, `/abort`,
`/purge [target]`, `/reject <reason>`.

`parse_slash` returns `Result<SlashCommand, Text>`; unknown commands,
malformed options and missing required arguments are typed errors.
`candidates(prefix)` mirrors the REPL completer: it returns sorted command
names starting with the prefix and excludes an exact match.

## Build and test

```bash
./scripts/check_helios.sh
helios test hl/cli/args.hl
helios test hl/cli/slash.hl
helios test hl/cli/status.hl
helios test hl/cli/tui.hl
helios build hl/cli/main.hl -o target/synap-cli
./target/synap-cli --help
./target/synap-cli status --json
./target/synap-cli status --tui
./target/synap-cli tui --theme light
```

## Gaps

- `start`, `stop`, `restart`, `chat`, `session`, `server`, and non-`stats`
  graph actions are parsed and validated, but not executed by the Wave 5A
  binary; they exit non-zero with a clear message. Process supervision and the
  interactive REPL remain in the Python CLI.
- The TUI is a one-shot frame renderer: `tui.hl` builds frames for the
  dashboard, chat turns, diffs and critic modal, but the binary does not yet
  run a multi-frame event loop over `term_read_event`.
- `graph stats` does not open KùzuDB directly; it reads the gateway endpoint
  and reports `OFFLINE` when the gateway is unreachable.
- Live status probes use the HTTP client without configurable timeouts and
  Docker is probed through the socket path rather than `docker info`.
- `term_theme_style` rejects the role names `success`, `warning`, `info`,
  `dim` and `bold` (they return plain text); `ok`, `warn`, `title`, `accent`,
  `muted`, `border`, `error` and `selected` are accepted.
