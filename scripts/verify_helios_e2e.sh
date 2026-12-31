#!/usr/bin/env bash
set -euo pipefail

# End-to-end verification for the pure-Helios Synap stack (Wave 6).
#
# 1. Builds synap-gateway, synap-cli and synap-probes via check_helios.sh --build.
# 2. Runs every helios test suite under hl/ and enforces >= 477 passed / 0 failed.
# 3. Starts an isolated mock Infernus upstream on an ephemeral localhost port.
# 4. Starts synap-gateway against that mock and verifies health, cluster status
#    parity with synap-cli, model/completion passthrough, SSE streaming,
#    static traversal 403, honest sensory 503 and CLI/probes binaries.
# 5. Stops every process it started and asserts zero orphans remain.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

HELIOS_BIN="${HELIOS_BIN:-/home/cmarin78/.local/bin/helios}"
if [[ ! -x "$HELIOS_BIN" ]]; then
  HELIOS_BIN="$(command -v helios || true)"
fi
if [[ -z "$HELIOS_BIN" || ! -x "$HELIOS_BIN" ]]; then
  echo "verify_helios_e2e: helios executable not found" >&2
  exit 1
fi

export HELIOS_HTTP_ALLOW_LIVE=1

TMP="$(mktemp -d)"
PIDS=()
FAILURES=0

cleanup() {
  local code=$?
  trap - EXIT INT TERM
  set +e
  for pid in "${PIDS[@]:-}"; do
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
      kill -TERM "$pid" 2>/dev/null
    fi
  done
  local deadline=$(( $(date +%s) + 5 ))
  for pid in "${PIDS[@]:-}"; do
    if [[ -n "$pid" ]]; then
      while kill -0 "$pid" 2>/dev/null && (( $(date +%s) < deadline )); do
        sleep 0.05
      done
      if kill -0 "$pid" 2>/dev/null; then
        kill -KILL "$pid" 2>/dev/null
      fi
      wait "$pid" 2>/dev/null
    fi
  done
  rm -rf "$TMP"
  exit "$code"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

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

free_port() {
  python3 - <<'PY'
import socket
sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
sock.bind(("127.0.0.1", 0))
print(sock.getsockname()[1])
sock.close()
PY
}

wait_for_http() {
  local url="$1"
  local label="$2"
  local log="$3"
  local attempt=0
  while (( attempt < 100 )); do
    if curl -fsS --max-time 1 "$url" >/dev/null 2>&1; then
      return 0
    fi
    attempt=$((attempt + 1))
    sleep 0.05
  done
  echo "verify_helios_e2e: $label did not become ready at $url" >&2
  if [[ -f "$log" ]]; then
    echo "--- $label log ---" >&2
    cat "$log" >&2
  fi
  return 1
}

stop_all() {
  local pid deadline alive
  for pid in "${PIDS[@]:-}"; do
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
      kill -TERM "$pid" 2>/dev/null || true
    fi
  done
  deadline=$(( $(date +%s) + 5 ))
  for pid in "${PIDS[@]:-}"; do
    if [[ -n "$pid" ]]; then
      while kill -0 "$pid" 2>/dev/null && (( $(date +%s) < deadline )); do
        sleep 0.05
      done
    fi
  done
  alive=0
  for pid in "${PIDS[@]:-}"; do
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
      alive=$((alive + 1))
      kill -KILL "$pid" 2>/dev/null || true
    fi
  done
  for pid in "${PIDS[@]:-}"; do
    if [[ -n "$pid" ]]; then
      wait "$pid" 2>/dev/null || true
    fi
  done
  PIDS=()
  if (( alive > 0 )); then
    return 1
  fi
  return 0
}

echo "== Build =="
"$ROOT/scripts/check_helios.sh" --build
for bin in synap-cli synap-gateway synap-probes; do
  if [[ -x "$ROOT/target/$bin" ]]; then
    size="$(stat -c '%s' "$ROOT/target/$bin")"
    pass "built target/$bin (${size} bytes)"
  else
    fail "missing binary target/$bin"
  fi
done

echo "== Helios test suites =="
suite_files=0
total_tests=0
total_passed=0
total_failed=0
bad_suites=0
while IFS= read -r hl_file; do
  suite_files=$((suite_files + 1))
  suite_out=""
  suite_rc=0
  suite_out="$("$HELIOS_BIN" test "$hl_file" 2>&1)" || suite_rc=$?
  summary="$(printf '%s\n' "$suite_out" | grep -E '^[0-9]+ tests, [0-9]+ passed, [0-9]+ failed$' | tail -1 || true)"
  if [[ -z "$summary" ]]; then
    bad_suites=$((bad_suites + 1))
    echo "FAIL: suite $hl_file produced no summary"
    printf '%s\n' "$suite_out"
    continue
  fi
  read -r tests passed failed < <(printf '%s\n' "$summary" | sed -E 's/^([0-9]+) tests, ([0-9]+) passed, ([0-9]+) failed$/\1 \2 \3/')
  total_tests=$((total_tests + tests))
  total_passed=$((total_passed + passed))
  total_failed=$((total_failed + failed))
  if (( suite_rc != 0 || failed != 0 )); then
    bad_suites=$((bad_suites + 1))
    echo "FAIL: suite $hl_file -> $summary (exit $suite_rc)"
    printf '%s\n' "$suite_out" | grep -E 'FAILED|error:' || true
  fi
done < <(find "$ROOT/hl" -type f -name '*.hl' | sort)

if (( bad_suites > 0 || total_failed != 0 || total_tests < 477 )); then
  fail "helios test suites ($suite_files files, $total_tests tests, $total_passed passed, $total_failed failed)"
else
  pass "helios test suites ($suite_files files, $total_tests tests, $total_passed passed, $total_failed failed, requirement >= 477)"
fi

echo "== Mock Infernus upstream =="
MOCK_PORT="$(free_port)"
MOCK_URL="http://127.0.0.1:${MOCK_PORT}"
cat > "$TMP/mock_infernus.py" <<'PY'
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("mock-infernus: " + (fmt % args) + "\n")

    def _send_json(self, code, payload):
        data = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)
        self.wfile.flush()
        self.close_connection = True

    def _send_text(self, code, text, content_type="text/plain; charset=utf-8"):
        data = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)
        self.wfile.flush()
        self.close_connection = True

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/health":
            self._send_json(200, {"status": "ok", "engine": "mock-infernus"})
        elif path == "/props":
            self._send_json(200, {
                "model_alias": "mock-infernus",
                "model_path": "/mock/mock-infernus.gguf",
                "model_ftype": "Q4_K_M",
                "total_slots": 2,
            })
        elif path == "/slots":
            self._send_json(200, [
                {"id": 0, "is_processing": False, "n_ctx": 4096},
                {"id": 1, "is_processing": False, "n_ctx": 4096},
            ])
        elif path == "/metrics":
            self._send_text(
                200,
                "llamacpp:prompt_tokens_cached_total 120\n"
                "llamacpp:prompt_tokens_total 400\n",
            )
        elif path == "/v1/models":
            self._send_json(200, {
                "object": "list",
                "data": [{"id": "mock-infernus", "object": "model"}],
            })
        elif path == "/api/tools":
            self._send_json(200, {
                "tools": [{"name": "ping", "description": "mock tool"}],
            })
        elif path == "/api/graph/stats":
            self._send_json(200, {
                "concepts": 3,
                "correlation_edges": 2,
                "universes": 1,
                "episodic_events": 4,
                "decisions": 1,
            })
        else:
            self._send_json(404, {"error": "not found", "path": path})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        path = self.path.split("?", 1)[0]
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            payload = {}
        if path in ("/v1/chat/completions", "/v1/completions"):
            if payload.get("stream"):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Transfer-Encoding", "chunked")
                self.send_header("Connection", "close")
                self.end_headers()
                chunks = [
                    b'data: {"id":"mock-sse-1","object":"chat.completion.chunk","choices":[{"index":0,"delta":{"content":"Hello"}}]}\n\n',
                    b'data: {"id":"mock-sse-1","object":"chat.completion.chunk","choices":[{"index":0,"delta":{"content":" from Infernus"}}]}\n\n',
                    b"data: [DONE]\n\n",
                ]
                for chunk in chunks:
                    self.wfile.write(f"{len(chunk):x}\r\n".encode("ascii") + chunk + b"\r\n")
                    self.wfile.flush()
                    time.sleep(0.005)
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
                self.close_connection = True
            else:
                self._send_json(200, {
                    "id": "mock-nonstream-1",
                    "object": "chat.completion",
                    "model": "mock-infernus",
                    "choices": [{
                        "index": 0,
                        "message": {"role": "assistant", "content": "mock reply"},
                        "finish_reason": "stop",
                    }],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16},
                })
        else:
            self._send_json(404, {"error": "not found", "path": path})


if __name__ == "__main__":
    port = int(sys.argv[1])
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.serve_forever()
PY

mock_started="$(now_ms)"
python3 "$TMP/mock_infernus.py" "$MOCK_PORT" >"$TMP/mock.log" 2>&1 &
MOCK_PID=$!
PIDS+=("$MOCK_PID")
if wait_for_http "$MOCK_URL/health" "mock-infernus" "$TMP/mock.log"; then
  mock_ready_ms=$(( $(now_ms) - mock_started ))
  pass "mock Infernus ready at $MOCK_URL (${mock_ready_ms} ms)"
else
  fail "mock Infernus did not start"
fi

echo "== Gateway =="
GW_PORT="$(free_port)"
GATEWAY_URL="http://127.0.0.1:${GW_PORT}"
CPU_URL="http://127.0.0.1:$(free_port)"
SEARXNG_URL="http://127.0.0.1:$(free_port)"
DB_PATH="$TMP/absent_kuzu_graph"
WAL_PATH="$TMP/absent_episodic_wal.duckdb"

gw_started="$(now_ms)"
env -u SYNAP_INFERENCE_BACKEND -u SYNAP_INFERNUS_URL -u SYNAP_GPU_MASTER_URL \
  -u SYNAP_MAIN_MODEL -u SYNAP_WORKER_MODEL -u SYNAP_ORCHESTRA_BIN \
  -u SYNAP_HARDWARE_GPU_LABEL -u SYNAP_HARDWARE_CPU_LABEL -u SYNAP_HARDWARE_RAM_LABEL \
  -u SYNAP_SEARCH_PROVIDER -u SYNAP_BRAVE_SEARCH_API_KEY \
  -u SYNAP_TAVILY_SEARCH_API_KEY -u SYNAP_LANGSEARCH_API_KEY \
  HELIOS_HTTP_ALLOW_LIVE=1 \
  SYNAP_GATEWAY_URL="$GATEWAY_URL" \
  SYNAP_SEARXNG_URL="$SEARXNG_URL" \
  SYNAP_DB_PATH="$DB_PATH" \
  SYNAP_WAL_PATH="$WAL_PATH" \
  "$ROOT/target/synap-gateway" \
  --host 127.0.0.1 --port "$GW_PORT" \
  --upstream "$MOCK_URL" --gpu-url "$MOCK_URL" --cpu-url "$CPU_URL" \
  --static-dir "$ROOT/src/gateway/static" >"$TMP/gateway.log" 2>&1 &
GW_PID=$!
PIDS+=("$GW_PID")
if wait_for_http "$GATEWAY_URL/health" "synap-gateway" "$TMP/gateway.log"; then
  gw_ready_ms=$(( $(now_ms) - gw_started ))
  pass "synap-gateway ready at $GATEWAY_URL (${gw_ready_ms} ms)"
else
  fail "synap-gateway did not start"
fi

echo "== synap-cli status and graph =="
cli_started="$(now_ms)"
if env -u SYNAP_INFERENCE_BACKEND \
  -u SYNAP_MAIN_MODEL -u SYNAP_WORKER_MODEL -u SYNAP_ORCHESTRA_BIN \
  -u SYNAP_HARDWARE_GPU_LABEL -u SYNAP_HARDWARE_CPU_LABEL -u SYNAP_HARDWARE_RAM_LABEL \
  HELIOS_HTTP_ALLOW_LIVE=1 \
  SYNAP_INFERNUS_URL="$MOCK_URL" \
  SYNAP_GPU_MASTER_URL="$CPU_URL" \
  SYNAP_CPU_WORKER_URL="$CPU_URL" \
  SYNAP_GATEWAY_URL="$GATEWAY_URL" \
  SYNAP_SEARXNG_URL="$SEARXNG_URL" \
  SYNAP_DB_PATH="$DB_PATH" \
  SYNAP_WAL_PATH="$WAL_PATH" \
  "$ROOT/target/synap-cli" status --json >"$TMP/cli_status.json" 2>"$TMP/cli_status.err"; then
  pass "synap-cli status --json exited 0"
else
  fail "synap-cli status --json failed: $(cat "$TMP/cli_status.err")"
fi
if env HELIOS_HTTP_ALLOW_LIVE=1 SYNAP_GATEWAY_URL="$GATEWAY_URL" \
  "$ROOT/target/synap-cli" graph stats --json >"$TMP/cli_graph.json" 2>"$TMP/cli_graph.err"; then
  if python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); assert d["source"]=="gateway" and d["concepts"]==3 and d["correlation_edges"]==2' "$TMP/cli_graph.json"; then
    pass "synap-cli graph stats --json reads /api/graph/stats through the gateway"
  else
    fail "synap-cli graph stats --json unexpected output: $(cat "$TMP/cli_graph.json")"
  fi
else
  fail "synap-cli graph stats --json failed: $(cat "$TMP/cli_graph.err")"
fi
if "$ROOT/target/synap-cli" --help >"$TMP/cli_help.txt" 2>&1; then
  if grep -qi 'synap' "$TMP/cli_help.txt"; then
    pass "synap-cli --help prints usage"
  else
    fail "synap-cli --help missing synap usage"
  fi
else
  fail "synap-cli --help exited non-zero"
fi
cli_ms=$(( $(now_ms) - cli_started ))

echo "== synap-probes =="
probes_started="$(now_ms)"
probe_health="$(env HELIOS_HTTP_ALLOW_LIVE=1 "$ROOT/target/synap-probes" health "$MOCK_URL")" || true
probe_slots="$(env HELIOS_HTTP_ALLOW_LIVE=1 "$ROOT/target/synap-probes" slots "$MOCK_URL")" || true
probe_model="$(env HELIOS_HTTP_ALLOW_LIVE=1 "$ROOT/target/synap-probes" model "$MOCK_URL")" || true
probe_gw="$(env HELIOS_HTTP_ALLOW_LIVE=1 "$ROOT/target/synap-probes" health "$GATEWAY_URL")" || true
if python3 -c 'import json,sys
health=json.loads(sys.argv[1]); slots=json.loads(sys.argv[2]); model=json.loads(sys.argv[3]); gw=json.loads(sys.argv[4])
assert health["ok"] is True, health
assert len(slots)==2 and slots[0]["n_ctx"]==4096, slots
assert model["model"]=="mock-infernus", model
assert gw["ok"] is True, gw' "$probe_health" "$probe_slots" "$probe_model" "$probe_gw"; then
  pass "synap-probes health/slots/model against mock and gateway"
else
  fail "synap-probes unexpected output: health=$probe_health slots=$probe_slots model=$probe_model gw=$probe_gw"
fi
probes_ms=$(( $(now_ms) - probes_started ))

echo "== HTTP / E2E assertions =="
cat > "$TMP/e2e_checks.py" <<'PY'
import json
import sys
import time
import urllib.error
import urllib.request

gateway_url, mock_url, cli_status_path, gw_status_path = sys.argv[1:5]
failures = []
check_started = time.perf_counter()


def record(name, condition, detail=""):
    if condition:
        print("PASS: " + name)
    else:
        print("FAIL: " + name + (" " + detail if detail else ""))
        failures.append(name)


def request(method, url, body=None, headers=None, timeout=10):
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


status, _headers, data = request("GET", gateway_url + "/health")
health = json.loads(data)
record(
    "gateway /health",
    status == 200
    and health.get("status") == "ok"
    and health.get("engine") == "synap-gateway-hl"
    and health.get("inference_backend") == "infernus"
    and health.get("active_universes") == 0
    and health.get("gpu_master") == mock_url
    and health.get("model") == "Qwen2.5-14B-Instruct-Q4_K_M",
    json.dumps(health),
)

status, _headers, data = request("GET", gateway_url + "/api/cluster/status")
cluster = json.loads(data)
with open(gw_status_path, "w", encoding="utf-8") as handle:
    json.dump(cluster, handle)
gpu = cluster.get("gpu_master", {})
cpu = cluster.get("cpu_pool", {})
routing = cluster.get("routing", {})
search = cluster.get("search", {})
components = cluster.get("components", [])
record(
    "gateway /api/cluster/status GPU probe",
    status == 200
    and gpu.get("online") is True
    and gpu.get("model") == "mock-infernus"
    and gpu.get("model_source") == "measured",
    json.dumps(gpu),
)
record(
    "gateway /api/cluster/status CPU offline fail-closed",
    cpu.get("online") is False and cpu.get("model_source") == "configured",
    json.dumps(cpu),
)
record(
    "gateway /api/cluster/status routing and search",
    routing.get("policy") == "weighted-fair-queueing"
    and routing.get("gpu_master", {}).get("weight") == 38.0
    and routing.get("cpu_pool", {}).get("slots") == 4
    and routing.get("prefix_cache_hit_rate") == 0.2308
    and search.get("configured_provider") == "auto"
    and search.get("active_provider") == "searxng",
    json.dumps({"routing": routing, "search": search}),
)
fields = [item.get("field") for item in components]
online_count = sum(1 for item in components if item.get("online"))
record(
    "gateway /api/cluster/status six components",
    len(components) == 6
    and fields == ["gpu", "cpu", "gateway", "searxng", "storage", "docker"]
    and cluster.get("total") == 6
    and cluster.get("online_count") == online_count
    and components[0].get("online") is gpu.get("online"),
    json.dumps({"fields": fields, "online_count": cluster.get("online_count")}),
)

try:
    with open(cli_status_path, "r", encoding="utf-8") as handle:
        cli = json.load(handle)
    parity = (
        cli.get("components") == components
        and cli.get("online_count") == cluster.get("online_count")
        and cli.get("total") == cluster.get("total")
    )
    record(
        "gateway /api/cluster/status parity with synap-cli status",
        parity,
        json.dumps({"cli": cli.get("components"), "gateway": components}),
    )
except Exception as exc:  # noqa: BLE001
    record("gateway /api/cluster/status parity with synap-cli status", False, str(exc))

status, _headers, data = request("GET", gateway_url + "/v1/models")
models = json.loads(data)
record(
    "GET /v1/models passthrough",
    status == 200 and any(item.get("id") == "mock-infernus" for item in models.get("data", [])),
    json.dumps(models),
)

payload = json.dumps({
    "model": "mock-infernus",
    "messages": [{"role": "user", "content": "hello"}],
    "stream": False,
}).encode("utf-8")
status, _headers, data = request(
    "POST",
    gateway_url + "/v1/chat/completions",
    payload,
    {"Content-Type": "application/json"},
)
completion = json.loads(data)
record(
    "POST /v1/chat/completions non-stream passthrough",
    status == 200
    and completion.get("choices", [{}])[0].get("message", {}).get("content") == "mock reply",
    json.dumps(completion),
)

sse_payload = json.dumps({
    "model": "mock-infernus",
    "messages": [{"role": "user", "content": "hello"}],
    "stream": True,
}).encode("utf-8")
sse_req = urllib.request.Request(
    gateway_url + "/v1/chat/completions",
    data=sse_payload,
    method="POST",
    headers={"Content-Type": "application/json"},
)
sse_status = 0
sse_content_type = ""
sse_lines = []
first_chunk_s = None
sse_started = time.perf_counter()
try:
    with urllib.request.urlopen(sse_req, timeout=10) as resp:
        sse_status = resp.status
        sse_content_type = resp.headers.get("Content-Type", "")
        while True:
            line = resp.readline()
            if not line:
                break
            if first_chunk_s is None and line.strip():
                first_chunk_s = time.perf_counter() - sse_started
            sse_lines.append(line.decode("utf-8", "replace"))
except Exception as exc:  # noqa: BLE001
    sse_lines.append("ERROR: " + str(exc))
sse_total_s = time.perf_counter() - sse_started
sse_text = "".join(sse_lines)
record(
    "POST /v1/chat/completions SSE streaming",
    sse_status == 200
    and "text/event-stream" in sse_content_type
    and "Hello" in sse_text
    and "from Infernus" in sse_text
    and "[DONE]" in sse_text
    and first_chunk_s is not None
    and first_chunk_s < sse_total_s,
    repr(sse_text),
)

for method, path in (
    ("GET", "/api/sensory/readiness"),
    ("GET", "/api/vision/status"),
    ("POST", "/api/audio/transcribe"),
    ("GET", "/api/presence/briefing"),
):
    status, _headers, data = request(
        method,
        gateway_url + path,
        b"" if method == "POST" else None,
        {"Content-Type": "application/json"} if method == "POST" else None,
    )
    try:
        body = json.loads(data)
    except Exception:  # noqa: BLE001
        body = {}
    record(
        "sensory honest 503 %s %s" % (method, path),
        status == 503
        and body.get("readiness") is False
        and body.get("http_status") == 503
        and body.get("code") == "unavailable"
        and "unavailable" in body.get("detail", ""),
        json.dumps({"status": status, "body": body}),
    )

status, _headers, data = request("GET", gateway_url + "/api/tools")
tools = json.loads(data)
record(
    "reverse proxy passthrough /api/tools",
    status == 200
    and tools.get("tools", [{}])[0].get("name") == "ping",
    json.dumps(tools),
)

print(
    "E2E_TIMING http_checks_ms=%d sse_first_chunk_ms=%.1f sse_total_ms=%.1f"
    % (
        int((time.perf_counter() - check_started) * 1000),
        (first_chunk_s or 0.0) * 1000.0,
        sse_total_s * 1000.0,
    )
)
if failures:
    print("E2E_CHECKS_FAILED=" + ",".join(failures))
    sys.exit(1)
print("E2E_CHECKS=PASS")
PY

checks_started="$(now_ms)"
checks_rc=0
python3 "$TMP/e2e_checks.py" \
  "$GATEWAY_URL" "$MOCK_URL" "$TMP/cli_status.json" "$TMP/gw_status.json" \
  >"$TMP/checks.out" 2>&1 || checks_rc=$?
cat "$TMP/checks.out"
if (( checks_rc == 0 )); then
  pass "HTTP and binary checks passed"
else
  fail "HTTP and binary checks failed (exit $checks_rc)"
fi
checks_ms=$(( $(now_ms) - checks_started ))

echo "== Static traversal guard =="
traversal_dotdot="$(curl -s -o /dev/null -w '%{http_code}' --path-as-is "$GATEWAY_URL/static/../README.md")"
if [[ "$traversal_dotdot" == "403" ]]; then
  pass "static traversal 403 (/static/../README.md)"
else
  fail "static traversal expected 403, got $traversal_dotdot"
fi
traversal_encoded="$(curl -s -o /dev/null -w '%{http_code}' --path-as-is "$GATEWAY_URL/static/%2e%2e/README.md")"
if [[ "$traversal_encoded" == "403" ]]; then
  pass "static encoded traversal 403 (/static/%2e%2e/README.md)"
else
  fail "static encoded traversal expected 403, got $traversal_encoded"
fi
traversal_prefix="$(curl -s -o /dev/null -w '%{http_code}' --path-as-is "$GATEWAY_URL/static/..%2f..%2fREADME.md")"
if [[ "$traversal_prefix" == "403" ]]; then
  pass "static prefix traversal 403 (/static/..%2f..%2fREADME.md)"
else
  fail "static prefix traversal expected 403, got $traversal_prefix"
fi

echo "== Teardown =="
if stop_all; then
  pass "clean teardown (zero orphan processes from gateway/mock)"
else
  fail "teardown required SIGKILL (orphan process remained)"
fi

echo "E2E_TIMING mock_startup_ms=${mock_ready_ms:-0} gateway_startup_ms=${gw_ready_ms:-0} cli_ms=${cli_ms:-0} probes_ms=${probes_ms:-0} checks_ms=${checks_ms:-0}"
if (( FAILURES > 0 )); then
  echo "E2E_RESULT: FAIL ($FAILURES failure(s))"
  exit 1
fi
echo "E2E_RESULT: PASS"
