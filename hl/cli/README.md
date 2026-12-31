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
  CPU Worker Pool, Gateway, SearXNG, Kronos Storage and Orchestra Sandbox
  (zero-daemon rootless OCI via `Helios-Orchestra`), plus deterministic text
  and JSON formatters. The struct and JSON field name `docker` is kept as a
  backward-compatible alias while the displayed label is `Orchestra Sandbox`.
  Pure; covered by `test_*`.
- `tui.hl` — pure `std::term` frame builders for the agent TUI: banner,
  4-tab interactive view (`status`, `chat`, `graph`, `sessions`), status
  dashboard, chat turn, diff panel and critic modal. No raw-mode side effects;
  covered by `test_*`.
- `chat.hl` — interactive chat REPL plus `--simulated` offline simulator,
  live `POST /v1/chat/completions` and slash-command dispatch through
  `slash.hl`. Pure request/response/slash helpers covered by `test_*`.
- `supervisor.hl` — process lifecycle for the pure-Helios stack: state
  directory resolution, binary/model resolution, exact launch argv for
  `gateway`, `server` (`hl-server`) and `worker`, PID-file helpers and
  `start`/`stop`/`restart` (SIGTERM only to the validated PID in our own PID
  file; no `pkill`/`killall`). Pure resolution/argv/PID helpers covered by
  `test_*` without spawning processes.
- `main.hl` — binary entry dispatching `help`, `status`, `status --tui`,
  `tui` (interactive loop or `--once` preview), `chat`, `graph stats`,
  `start`, `stop` and `restart`.

## Commands

Top-level commands: `start`, `stop`, `restart`, `status`, `tui`, `chat`,
`graph`, `session`, `server`, `help`.

Targets: `all`, `gateway`, `server`, `worker` (validated for
`start`/`stop`/`restart`).

Actions: `graph [stats|dead-ends|audit|history|revalidate]`,
`session [list|fork]`, `server [start|stop|status]`.

Flags: `--simulated` (chat), `-m`/`--message <text>` (chat), `--universe <id>`
(chat/session), `--limit <positive int>` (graph), `--json`, `--tui` (status),
`--theme <dark|light|mono>` (status/tui), `--once` (tui), `--help`/`-h`.

The pure-Helios binary implements `help`, `status` (text, `--json` or
`--tui`), `tui` (interactive loop, or `--once` one-shot preview), `chat`
(live gateway, `--simulated`, `-m` single-shot), `graph stats`
(gateway-backed, read-only, or `--json`) and `start`/`stop`/`restart`
(process supervision). `status` probes are read-only and
degrade to `OFFLINE` when a service does not answer. The sandbox component
probes the `Helios-Orchestra` binary in order: `SYNAP_ORCHESTRA_BIN` override,
`~/.local/bin/helios-orchestra`, then
`/home/cmarin78/Documents/Projects/Antigravity/Helios-Orchestra/target/helios-orchestra`.
It reports `ONLINE` only when an executable file is found (endpoint = resolved
binary path, otherwise `orchestra://rootless-oci`), and only notes the legacy
`/var/run/docker.sock` when present without touching Docker. The JSON
component keeps the `field` value `docker` for backward compatibility; the
gateway `/api/cluster/status` resolves the same fixed paths so component
parity is preserved. No process is started, stopped or killed.

## Process supervision

`synap-cli start|stop|restart [all|gateway|server|worker]` manages the
pure-Helios stack with PID files and logs under the state directory:

- State dir: `SYNAP_STATE_DIR`, else `$XDG_STATE_HOME/synap`, else
  `$HOME/.local/state/synap`. Files are `gateway.pid`/`gateway.log`,
  `server.pid`/`server.log` and `worker.pid`/`worker.log`.
- `all` expands to `server`, `worker`, `gateway` in that order.
- Binary resolution (env override first, then fallbacks):
  - `SYNAP_GATEWAY_BIN` -> `~/.local/bin/synap-gateway` -> `target/synap-gateway`
  - `SYNAP_INFERNUS_BIN` -> `~/.local/bin/hl-server` -> `/home/cmarin78/Documents/Projects/pi/helios-infer/target/hl-server`
  - `SYNAP_KRONOS_BIN` -> `~/.local/bin/kronos` -> `/home/cmarin78/Documents/Projects/pi/kronos/bin/kronos` (optional)
- Launch commands:
  - `gateway`: `env HELIOS_HTTP_ALLOW_LIVE=1 SYNAP_GATEWAY_URL=http://<host>:<port> <bin> --host <host> --port <port> --gpu-url <url> --cpu-url <url>`
    (host/port from `SYNAP_GATEWAY_HOST`/`SYNAP_GATEWAY_PORT` and
    `SYNAP_GATEWAY_URL`; GPU URL from `SYNAP_INFERNUS_URL` ->
    `SYNAP_GPU_MASTER_URL` -> `http://127.0.0.1:8081`; CPU URL from
    `SYNAP_CPU_WORKER_URL` -> `http://127.0.0.1:8082`).
  - `server`/`worker`: `env -C <helios-infer root> HELIOS_GPU_BACKEND=vulkan HELIOS_HTTP_ALLOW_LIVE=1 <hl-server> --model <path> --kv-dtype f16 --ctx <ctx> --max-tokens <max> --port <port> [--runner <hl-runner>]`.
    Ports default to `8081`/`8082` (or `SYNAP_INFERNUS_PORT`/`SYNAP_SERVER_PORT`
    and `SYNAP_WORKER_PORT`/URL-derived ports); `SYNAP_MODEL`/`SYNAP_MAIN_MODEL`
    and `SYNAP_WORKER_MODEL` override the model paths; `SYNAP_CTX_SIZE`
    (default `32768`) and `SYNAP_MAX_TOKENS` (default `2048`,
    `SYNAP_WORKER_MAX_TOKENS` for worker) tune generation. Missing binaries or
    models fail closed with a clear message and never spawn a process.
  - When `hl-server` is resolved beside `target/hl-runner` (the helios-infer
    checkout), the supervisor passes `env -C <checkout>` and `--runner
    <hl-runner>` so both the resident runner and `shaders/*.spv` resolve from
    any working directory.
- `stop` reads only the component's PID file, validates it is a positive
  parsed PID that is still alive, sends SIGTERM (SIGKILL only if it survives
  the grace loop), and removes the PID file. Stale or invalid PID files are
  removed without signalling anything. No `pkill`/`killall` is ever used.

## Agent TUI

`status --tui` and `tui` run a real interactive event loop with Helios
v4.23.0 `std::term`: `term_enter_raw` + `term_enable_mouse`, a redraw built by
`tui::render_tab_view_ctx` written with `term_write_raw`, and
`term_read_event(250)` for input. Every exit path runs `term_disable_mouse`
and `term_exit_raw` so raw mode never leaks. Keybinds: `1`-`4` / `Tab` /
`Left`/`Right` switch tabs, `r` re-probes the cluster and graph stats, `t`
cycles theme (`dark` -> `light` -> `mono`), and `q` / `Q` / `Esc` / `Ctrl-C`
quit. When stdin/stdout are not a TTY, `term_enter_raw` fails closed and the
command falls back to `status::format_text`. `tui --once` prints the single
colored dashboard frame without entering raw mode (deterministic preview for
tests). Plain `status`, `status --json`, `graph stats --json` and `--help` are
unchanged.

The 4 tabs are `0: status` (colorized component badges, online gauge, TTFT
sparkline, host hints), `1: chat` (markdown + tool-card transcript preview),
`2: graph` (live `/api/graph/stats` metrics card or honest `OFFLINE` state)
and `3: sessions` (active universe/backend info and quick commands). The
header banner shows `SYNAP · Universal Reasoning Graph`, the universe, theme
badge, live `● N/6 ONLINE` pill and an animated `term_spinner_frame("dots",
tick)`; the footer carries the keybinds. Badges map `ONLINE`/`READY` to `ok`,
`DEGRADED` to `warn` and `OFFLINE`/`ABSENT` to `error`.

`--theme` accepts `dark` (default), `light` or `mono`; unknown themes are
rejected by the parser.

`tui.hl` uses these `std::term` primitives:

- Banner/tabs/footer: `term_theme_style`, `term_spinner_frame`, `term_tabs`,
  `term_status_bar`, `term_frame_sync`.
- Status dashboard: `term_box_rounded`, `term_table`, `term_gauge` (online
  ratio), `term_sparkline` (TTFT history).
- Chat tab/turn: `term_markdown`, `term_tool_card`, `term_spinner_frame`,
  `term_progress_bar`.
- Diff panel: `term_diff_view`.
- Critic modal: `term_modal` (plus a themed key hint).

## Chat REPL

`chat` connects to `SYNAP_GATEWAY_URL` (default `http://127.0.0.1:8000`) and
POSTs `{"model", "messages", "stream": false, "universe"}` to
`/v1/chat/completions` with `X-Synap-Universe`. `--simulated` runs the
deterministic offline simulator; if the gateway is unreachable live mode prints
an honest `Gateway OFFLINE` message suggesting `--simulated`. `-m <message>`
sends a single turn and exits. Slash commands (`/help`, `/stats`, `/fork`,
`/exit`, `/quit`, etc.) are parsed and dispatched through `slash.hl`; `/exit`,
`/quit`, `/abort` or EOF exit 0 cleanly. Assistant replies render through
`term_markdown`.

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
helios test hl/cli/chat.hl
helios test hl/cli/supervisor.hl
helios build hl/cli/main.hl -o target/synap-cli
./target/synap-cli --help
./target/synap-cli status --json
./target/synap-cli status --tui
./target/synap-cli tui --theme light
./target/synap-cli tui --once
./target/synap-cli chat --simulated -m "hola"
```

## Gaps

- `session`, `server`, and non-`stats` graph actions are parsed and validated,
  but not executed by the pure-Helios binary; they exit non-zero with a clear
  message. Process supervision for `start`, `stop` and `restart` lives in
  `supervisor.hl`.
- Chat REPL handles slash commands locally (validated through `slash.hl`);
  most cognitive slash handlers (`/goal`, `/think`, `/dialectic`, ...) do not
  execute the Python backend pipeline from pure-Helios yet.
- `graph stats` does not open KùzuDB directly; it reads the gateway endpoint
  and reports `OFFLINE` when the gateway is unreachable.
- Live status probes use the HTTP client without configurable timeouts. The
  gateway `/api/cluster/status` route is effect-checked as `net, fs`, so its
  Orchestra probe resolves the two fixed filesystem candidates; the CLI also
  honors `SYNAP_ORCHESTRA_BIN`. The legacy Docker socket is only reported as a
  note, never probed or modified.
- `term_read_event` returns the event map directly in Helios v4.23.0 rather
  than raw escape bytes; `term_parse_event` remains the pure parser for raw
  byte strings and `main.hl` accepts both shapes.
- `term_enter_raw` itself emits alternate-screen, cursor and mouse toggles;
  `main.hl` still calls `term_enable_mouse` / `term_disable_mouse` explicitly.
- `term_theme_style` rejects the role names `success`, `warning`, `info`,
  `dim` and `bold` (they return plain text); `ok`, `warn`, `title`, `accent`,
  `muted`, `border`, `error` and `selected` are accepted.

## Live Infernus smoke

`supervisor.hl` was exercised against the real GPU `hl-server`
(`pi/helios-infer/target/hl-server`, Vulkan) with
`qwen2.5-0.5b-instruct-q8_0.gguf` and `target/synap-gateway` on ephemeral
ports: `/health`, `/props`, `/slots`, `/metrics`
(`llamacpp:prompt_tokens_cached_total`), `/v1/models`, non-stream and SSE
`/v1/chat/completions` all passed; timings are recorded in
`docs/architecture/HELIOS_CUTOVER_GATE.md` (Blocker 1).
