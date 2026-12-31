# Pure-Helios CLI (Wave 5A)

Thin pure-Helios port of the Synap CLI argument parser, slash-command grammar,
cluster status formatter and a minimal binary entry. Target: Helios v4.22.0.
All imports are downward siblings under `hl/cli/`, so the directory is
self-contained.

## Modules

- `args.hl` — strict `Result<CliArgs, Text>` parser for commands, targets and
  flags. Pure; covered by `test_*`.
- `slash.hl` — slash-command parsing/validation, aliases, dialectic
  `--approach`, and autocomplete candidate lookup. Pure; covered by `test_*`.
- `status.hl` — structured `ClusterStatus` model for GPU Master / Infernus,
  CPU Worker Pool, Gateway, SearXNG, Kronos Storage and Docker Sandbox, plus
  deterministic text and JSON formatters. Pure; covered by `test_*`.
- `main.hl` — binary entry dispatching `help`, `status` and `graph stats`.

## Commands

Top-level commands: `start`, `stop`, `restart`, `status`, `chat`, `graph`,
`session`, `server`, `help`.

Targets: `all`, `gateway`, `server`, `worker` (validated for
`start`/`stop`/`restart`).

Actions: `graph [stats|dead-ends|audit|history|revalidate]`,
`session [list|fork]`, `server [start|stop|status]`.

Flags: `--simulated` (chat), `-m`/`--message <text>` (chat), `--universe <id>`
(chat/session), `--limit <positive int>` (graph), `--json`, `--help`/`-h`.

The Wave 5A binary implements `help`, `status` (text or `--json`) and
`graph stats` (gateway-backed, read-only, or `--json`). `status` probes are
read-only and degrade to `OFFLINE` when a service does not answer; Docker is
detected by the presence of `/var/run/docker.sock`. No process is started,
stopped or killed.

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
helios build hl/cli/main.hl -o target/synap-cli
./target/synap-cli --help
./target/synap-cli status --json
```

## Gaps

- `start`, `stop`, `restart`, `chat`, `session`, `server`, and non-`stats`
  graph actions are parsed and validated, but not executed by the Wave 5A
  binary; they exit non-zero with a clear message. Process supervision and the
  interactive REPL remain in the Python CLI.
- `graph stats` does not open KùzuDB directly; it reads the gateway endpoint
  and reports `OFFLINE` when the gateway is unreachable.
- Live status probes use the HTTP client without configurable timeouts and
  Docker is probed through the socket path rather than `docker info`.
