#!/usr/bin/env bash
set -euo pipefail

# Live Kronos PG v3 end-to-end verification for the pure-Helios storage layer.
#
# 1. Builds hl/storage/kronos_e2e.hl into target/synap-kronos-e2e.
# 2. Starts an isolated `kronos --serve` on an ephemeral localhost port with a
#    temporary --data-dir, a throwaway random root password and a private
#    local transport socket/port.
# 3. Runs the native binary against it and validates every check + timing.
# 4. Tears down only the process it started (trap on EXIT/INT/TERM) and
#    removes the temporary directory. Pre-existing kronos processes are never
#    matched or signalled: cleanup keys strictly on this run's unique data dir.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

HELIOS_BIN="${HELIOS_BIN:-/home/cmarin78/.local/bin/helios}"
if [[ ! -x "$HELIOS_BIN" ]]; then
  HELIOS_BIN="$(command -v helios || true)"
fi
if [[ -z "$HELIOS_BIN" || ! -x "$HELIOS_BIN" ]]; then
  echo "verify_kronos_live: helios executable not found" >&2
  exit 1
fi

KRONOS_BIN="${KRONOS_BIN:-/home/cmarin78/Documents/Projects/pi/kronos/bin/kronos}"
if [[ ! -x "$KRONOS_BIN" ]]; then
  echo "verify_kronos_live: kronos executable not found: $KRONOS_BIN" >&2
  exit 1
fi

export HELIOS_HTTP_ALLOW_LIVE=1

TMP="$(mktemp -d "${TMPDIR:-/tmp}/kronos_live_XXXXXX")"
DATA_DIR="$TMP/data"
mkdir -p "$DATA_DIR"
KRONOS_PID=""
FAILURES=0

now_ms() {
  local up whole frac
  read -r up _ < /proc/uptime
  whole="${up%.*}"
  frac="${up#*.}"
  echo $(( whole * 1000 + 10#$frac * 10 ))
}

pass() {
  echo "PASS: $1"
}

fail() {
  echo "FAIL: $1"
  FAILURES=$((FAILURES + 1))
}

# PIDs whose cmdline references this run's unique data dir (ours only).
# pgrep never reports itself, and no unrelated kronos command line carries it.
matching_pids() {
  pgrep -f -- "$DATA_DIR" 2>/dev/null || true
}

cleanup() {
  local code=$?
  trap - EXIT INT TERM
  set +e
  if [[ -n "${KRONOS_PID:-}" ]] && kill -0 "$KRONOS_PID" 2>/dev/null; then
    kill -TERM "$KRONOS_PID" 2>/dev/null
  fi
  local pid deadline
  deadline=$(( $(date +%s) + 5 ))
  while (( $(date +%s) < deadline )); do
    if [[ -z "$(matching_pids)" ]]; then
      break
    fi
    sleep 0.05
  done
  while IFS= read -r pid; do
    [[ -n "$pid" ]] || continue
    kill -KILL "$pid" 2>/dev/null || true
  done < <(matching_pids)
  if [[ -n "${KRONOS_PID:-}" ]]; then
    while kill -0 "$KRONOS_PID" 2>/dev/null; do
      kill -KILL "$KRONOS_PID" 2>/dev/null
      break
    done
    wait "$KRONOS_PID" 2>/dev/null
  fi
  rm -rf "$TMP"
  if [[ -d "$TMP" ]]; then
    echo "verify_kronos_live: failed to remove $TMP" >&2
    code=1
  fi
  exit "$code"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

wait_for_port() {
  local port="$1"
  local deadline=$(( $(date +%s) + 15 ))
  while (( $(date +%s) < deadline )); do
    if [[ -n "$KRONOS_PID" ]] && ! kill -0 "$KRONOS_PID" 2>/dev/null; then
      return 1
    fi
    if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then
      return 0
    fi
    sleep 0.05
  done
  return 1
}

stop_kronos() {
  local pid deadline alive
  if [[ -n "$KRONOS_PID" ]] && kill -0 "$KRONOS_PID" 2>/dev/null; then
    kill -TERM "$KRONOS_PID" 2>/dev/null || true
  fi
  deadline=$(( $(date +%s) + 5 ))
  while (( $(date +%s) < deadline )); do
    if [[ -z "$(matching_pids)" ]] && { [[ -z "$KRONOS_PID" ]] || ! kill -0 "$KRONOS_PID" 2>/dev/null; }; then
      break
    fi
    sleep 0.05
  done
  while IFS= read -r pid; do
    [[ -n "$pid" ]] || continue
    kill -KILL "$pid" 2>/dev/null || true
  done < <(matching_pids)
  if [[ -n "$KRONOS_PID" ]]; then
    wait "$KRONOS_PID" 2>/dev/null || true
  fi
  alive=0
  if [[ -n "$KRONOS_PID" ]] && kill -0 "$KRONOS_PID" 2>/dev/null; then
    alive=$((alive + 1))
  fi
  if [[ -n "$(matching_pids)" ]]; then
    alive=$((alive + 1))
  fi
  if (( alive > 0 )); then
    return 1
  fi
  return 0
}

echo "== Build =="
mkdir -p "$ROOT/target"
build_started="$(now_ms)"
"$HELIOS_BIN" build "$ROOT/hl/storage/kronos_e2e.hl" -o "$ROOT/target/synap-kronos-e2e"
build_ms=$(( $(now_ms) - build_started ))
if [[ -x "$ROOT/target/synap-kronos-e2e" ]]; then
  size="$(stat -c '%s' "$ROOT/target/synap-kronos-e2e")"
  pass "built target/synap-kronos-e2e (${size} bytes, ${build_ms} ms)"
else
  fail "missing binary target/synap-kronos-e2e"
  exit 1
fi

echo "== Isolated kronos --serve =="
read -r KRONOS_PORT LOCAL_PORT < <(python3 - <<'PY'
import socket
socks = []
ports = []
for _ in range(2):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    ports.append(str(sock.getsockname()[1]))
    socks.append(sock)
print(" ".join(ports))
for sock in socks:
    sock.close()
PY
)
KRONOS_PWD="$(python3 - <<'PY'
import secrets
print(secrets.token_hex(24))
PY
)"
DSN="postgresql://root:${KRONOS_PWD}@127.0.0.1:${KRONOS_PORT}/kronos"

kronos_started="$(now_ms)"
(
  cd "$TMP"
  exec env HELIOS_HTTP_ALLOW_LIVE=1 KRONOS_ROOT_PASSWORD="$KRONOS_PWD" \
    "$KRONOS_BIN" --serve --port "$KRONOS_PORT" --local-port "$LOCAL_PORT" \
    --data-dir "$DATA_DIR" --socket "$TMP/kronos.sock"
) >"$TMP/kronos.log" 2>&1 &
KRONOS_PID=$!

if wait_for_port "$KRONOS_PORT"; then
  ready_ms=$(( $(now_ms) - kronos_started ))
  pass "kronos --serve ready at 127.0.0.1:${KRONOS_PORT} (${ready_ms} ms)"
else
  fail "kronos --serve did not listen on 127.0.0.1:${KRONOS_PORT}"
  if [[ -f "$TMP/kronos.log" ]]; then
    echo "--- kronos log ---" >&2
    cat "$TMP/kronos.log" >&2
  fi
  exit 1
fi

echo "== Kronos E2E binary =="
run_started="$(now_ms)"
e2e_rc=0
env HELIOS_HTTP_ALLOW_LIVE=1 SYNAP_KRONOS_DSN="$DSN" \
  "$ROOT/target/synap-kronos-e2e" >"$TMP/e2e.json" 2>"$TMP/e2e.err" || e2e_rc=$?
run_ms=$(( $(now_ms) - run_started ))
if [[ -s "$TMP/e2e.json" ]]; then
  cat "$TMP/e2e.json"
else
  echo "(no JSON output)"
fi
if [[ -s "$TMP/e2e.err" ]]; then
  echo "--- e2e stderr ---" >&2
  cat "$TMP/e2e.err" >&2
fi

if (( e2e_rc != 0 )); then
  fail "synap-kronos-e2e exited $e2e_rc"
else
  pass "synap-kronos-e2e exited 0 (${run_ms} ms wall)"
fi

verify_rc=0
python3 - "$TMP/e2e.json" >"$TMP/verify.out" 2>&1 <<'PY' || verify_rc=$?
import json
import sys

with open(sys.argv[1], "r", encoding="utf-8") as handle:
    doc = json.load(handle)

required = [
    "live_init_schema",
    "insert",
    "fetch",
    "insert_or_replace_upsert",
    "ordered_turn_query",
    "search_verbatim_accent_folded",
    "duplicate_pk_23505",
    "order_by_42703",
]
checks = doc.get("checks", {})
details = doc.get("details", {})
timings = doc.get("timings_us", {})

assert doc.get("ok") is True, f"ok is not true: {doc.get('ok')!r}"
failed = [name for name in required if checks.get(name) is not True]
assert not failed, f"failed checks: {failed}"
assert details.get("schema_applied") == 4, details
assert details.get("insert_rows") == 1, details
assert details.get("upsert_rows") == 1, details
assert details.get("upsert_summary") == "segunda version", details
assert details.get("ordered_ids") == "e2,e1,e0", details
assert details.get("search_ids") == "e0,e1", details
assert details.get("search_hits") == "4,1", details
assert "23505" in details.get("duplicate_error", ""), details
assert "42703" in details.get("order_by_42703_error", ""), details
for key in (
    "init_schema_us",
    "insert_event_us",
    "fetch_event_us",
    "upsert_us",
    "ordered_turn_query_us",
    "search_verbatim_us",
    "duplicate_pk_us",
    "order_by_42703_us",
    "total_us",
):
    assert isinstance(timings.get(key), int) and timings[key] >= 0, (key, timings)

for name in required:
    print(f"PASS: e2e {name}")
print("KRONOS_E2E_TIMINGS=" + json.dumps(timings, sort_keys=True))
PY
if [[ -s "$TMP/verify.out" ]]; then
  cat "$TMP/verify.out"
fi
if (( verify_rc == 0 )); then
  pass "e2e JSON checks and timings"
else
  fail "e2e JSON validation failed (exit $verify_rc)"
fi

echo "== Teardown =="
if stop_kronos; then
  pass "clean teardown (zero kronos processes referencing this run's data dir)"
else
  fail "teardown left a kronos process referencing this run's data dir"
fi

echo "KRONOS_TIMING startup_ms=${ready_ms:-0} build_ms=${build_ms:-0} e2e_wall_ms=${run_ms:-0}"
if (( FAILURES > 0 )); then
  echo "KRONOS_LIVE_RESULT: FAIL ($FAILURES failure(s))"
  exit 1
fi
echo "KRONOS_LIVE_RESULT: PASS"
