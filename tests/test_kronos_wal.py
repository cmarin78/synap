#!/usr/bin/env python3
"""Live tests for the opt-in Kronos episodic WAL adapter.

Run with ``PYTHONPATH=... python tests/test_kronos_wal.py``. The suite starts
``bin/kronos --serve`` on an ephemeral port and a temporary ``--data-dir``,
exercises CRUD/UTF-8/search/epoch-summary parity against the DuckDB
``EpisodicWAL``, checks factory routing and fail-closed behaviour, and verifies
clean teardown (no orphan daemon and no leftover temp directory).
"""

from __future__ import annotations

import hashlib
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from storage.episodic_log import EpisodicWAL, open_episodic_wal  # noqa: E402
from storage.kronos_wal import KronosEpisodicWAL  # noqa: E402

KRONOS_BIN = os.environ.get(
    "KRONOS_BIN", "/home/cmarin78/Documents/Projects/pi/kronos/bin/kronos"
)
KRONOS_PASSWORD = "testpass"
_FAILURES: list[str] = []


def check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    sock.close()
    return port


def _pids_matching(needle: str) -> list[int]:
    """Return PIDs (excluding this process) whose cmdline contains ``needle``."""
    hits: list[int] = []
    own = os.getpid()
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        pid = int(entry)
        if pid == own:
            continue
        try:
            raw = open(f"/proc/{pid}/cmdline", "rb").read()
        except OSError:
            continue
        if needle.encode() in raw:
            hits.append(pid)
    return hits


class KronosServer:
    """Ephemeral ``kronos --serve`` daemon for the test suite."""

    def __init__(self) -> None:
        self.port = _free_port()
        self.tmpdir = tempfile.mkdtemp(prefix="kronos_wal_tests_")
        self.proc: subprocess.Popen[bytes] | None = None
        self.dsn = (
            f"postgresql://root:{KRONOS_PASSWORD}@127.0.0.1:{self.port}/kronos"
        )

    def start(self) -> None:
        check(os.path.exists(KRONOS_BIN), f"kronos binary not found: {KRONOS_BIN}")
        env = dict(os.environ)
        env["HELIOS_HTTP_ALLOW_LIVE"] = "1"
        env["KRONOS_ROOT_PASSWORD"] = KRONOS_PASSWORD
        self.proc = subprocess.Popen(
            [
                KRONOS_BIN,
                "--serve",
                "--port",
                str(self.port),
                "--data-dir",
                self.tmpdir,
            ],
            cwd=self.tmpdir,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                output = b""
                if self.proc.stdout is not None:
                    output = self.proc.stdout.read()
                raise AssertionError(
                    f"kronos exited early ({self.proc.returncode}): "
                    f"{output.decode(errors='replace')[:400]}"
                )
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.2):
                    return
            except OSError:
                time.sleep(0.05)
        raise AssertionError(f"kronos did not listen on port {self.port}")

    def stop(self) -> None:
        if self.proc is not None:
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=5.0)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait(timeout=5.0)
            if self.proc.stdout is not None:
                self.proc.stdout.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def orphans(self) -> list[int]:
        return _pids_matching(self.tmpdir)


def _without(row: dict[str, Any], *fields: str) -> dict[str, Any]:
    return {key: value for key, value in row.items() if key not in fields}


def _expect_error(action: Callable[[], Any]) -> BaseException:
    try:
        action()
    except BaseException as exc:  # noqa: BLE001 - the test inspects the type
        return exc
    raise AssertionError("expected an exception, none was raised")


def test_crud_parity(wal: KronosEpisodicWAL, workdir: str) -> None:
    duck = EpisodicWAL(os.path.join(workdir, "crud.duckdb"))
    try:
        base_all = wal.count_events()
        payloads: list[tuple[str, str, int, str, str]] = [
            ("e0", "crud_u", 0, "USER", "hello world"),
        ]
        for turn in range(1, 10):
            payloads.append((f"e{turn}", "crud_u", turn, "ASSISTANT", f"reply {turn}"))
        payloads.append(("other", "crud_other", 0, "USER", "other universe"))

        for event_id, universe, turn, role, content in payloads:
            expected_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
            duck_hash = duck.append_event(event_id, universe, turn, role, content)
            kronos_hash = wal.append_event(event_id, universe, turn, role, content)
            check(duck_hash == expected_hash, f"duck hash mismatch for {event_id}")
            check(kronos_hash == expected_hash, f"kronos hash mismatch for {event_id}")

        # Duplicate primary key must fail with SQLSTATE 23505 on Kronos.
        duck_exc = _expect_error(
            lambda: duck.append_event("e0", "crud_u", 0, "USER", "duplicate")
        )
        kronos_exc = _expect_error(
            lambda: wal.append_event("e0", "crud_u", 0, "USER", "duplicate")
        )
        check(isinstance(duck_exc, Exception), "duplicate must raise on DuckDB")
        check(
            getattr(kronos_exc, "sqlstate", None) == "23505",
            f"duplicate event id must raise SQLSTATE 23505, got {kronos_exc!r}",
        )

        # fetch_event
        duck_row = duck.fetch_event("e0")
        kronos_row = wal.fetch_event("e0")
        check(duck_row is not None and kronos_row is not None, "fetch_event returned None")
        assert duck_row is not None and kronos_row is not None
        check(
            _without(duck_row, "timestamp") == _without(kronos_row, "timestamp"),
            "fetch_event parity mismatch",
        )
        check(isinstance(kronos_row["timestamp"], int), "timestamp must be an int")
        check(wal.fetch_event("missing") is None, "missing event must return None")
        check(wal.fetch_event("") is None, "empty event id must return None")

        # fetch_turns ordering and limit
        duck_turns = duck.fetch_turns("crud_u", limit=3)
        kronos_turns = wal.fetch_turns("crud_u", limit=3)
        check(
            [item["turn_index"] for item in kronos_turns] == [7, 8, 9],
            "fetch_turns must return the most recent turns oldest first",
        )
        check(
            [_without(item, "timestamp") for item in duck_turns]
            == [_without(item, "timestamp") for item in kronos_turns],
            "fetch_turns parity mismatch",
        )
        check(wal.fetch_turns("crud_u", limit=0) == [], "limit=0 must return []")
        check(
            all(item["universe_id"] == "crud_u" for item in kronos_turns),
            "fetch_turns leaked another universe",
        )

        # count_events
        check(wal.count_events("crud_u") == 10, "count_events universe mismatch")
        check(wal.count_events("nope") == 0, "count_events unknown universe")
        check(
            wal.count_events() == base_all + len(payloads),
            "count_events global mismatch",
        )
        check(duck.count_events() == len(payloads), "duck count_events mismatch")

        # fetch_by_turn_indices
        duck_idx = duck.fetch_by_turn_indices("crud_u", [9, 0, 5, 5, -1])
        kronos_idx = wal.fetch_by_turn_indices("crud_u", [9, 0, 5, 5, -1])
        check(
            [item["turn_index"] for item in kronos_idx] == [0, 5, 9],
            "fetch_by_turn_indices must return ascending unique indices",
        )
        check(
            [_without(item, "timestamp") for item in duck_idx]
            == [_without(item, "timestamp") for item in kronos_idx],
            "fetch_by_turn_indices parity mismatch",
        )
        check(wal.fetch_by_turn_indices("crud_u", []) == [], "empty indices -> []")
        check(wal.fetch_by_turn_indices("crud_u", [-1]) == [], "negative -> []")

        # UTF-8 round trip and folded search
        utf8_rows = [
            ("utf0", "utf8_u", 0, "ASSISTANT", "café naïve"),
            ("utf1", "utf8_u", 1, "USER", "¿Qué altitud…?"),
            ("utf2", "utf8_u", 2, "ASSISTANT", "héllo"),
        ]
        for event_id, universe, turn, role, content in utf8_rows:
            duck.append_event(event_id, universe, turn, role, content)
            wal.append_event(event_id, universe, turn, role, content)
        for event_id, _, _, _, content in utf8_rows:
            row = wal.fetch_event(event_id)
            check(row is not None and row["content"] == content, f"UTF-8 lost for {event_id}")
        utf_turns = wal.fetch_turns("utf8_u", limit=10)
        check(
            [item["content"] for item in utf_turns]
            == [row[4] for row in utf8_rows],
            "UTF-8 fetch_turns mismatch",
        )
        for terms, exclude, expected_ids in [
            (["CAFE"], False, ["utf0"]),
            (["naive"], False, ["utf0"]),
            (["hello"], False, ["utf2"]),
            (["altitud"], False, ["utf1"]),
            (["altitud"], True, []),
        ]:
            duck_hits = duck.search_verbatim(
                "utf8_u", terms, exclude_questions=exclude
            )
            kronos_hits = wal.search_verbatim(
                "utf8_u", terms, exclude_questions=exclude
            )
            check(
                [_without(item, "timestamp") for item in duck_hits]
                == [_without(item, "timestamp") for item in kronos_hits],
                f"UTF-8 search parity mismatch for {terms} exclude={exclude}",
            )
            check(
                [item["id"] for item in kronos_hits] == expected_ids,
                f"unexpected UTF-8 search ids for {terms}: {kronos_hits}",
            )
    finally:
        duck.close()


def test_search_verbatim_parity(wal: KronosEpisodicWAL, workdir: str) -> None:
    duck = EpisodicWAL(os.path.join(workdir, "search.duckdb"))
    try:
        events = [
            ("s0", "search_u", 0, "ASSISTANT", "the café altitude is 3200 meters"),
            ("s1", "search_u", 1, "USER", "what is the café altitude?"),
            ("s2", "search_u", 2, "USER", "¿Cuál es la altitud?"),
            ("s3", "search_u", 3, "ASSISTANT", "priority token foobar appears here"),
            ("s4", "search_u", 4, "ASSISTANT", "generic foobar only"),
            ("s5", "search_u", 5, "USER", "plain user statement about foobar"),
            ("s6", "search_u", 6, "ASSISTANT", "axb wildcard marker"),
            ("s7", "search_u", 7, "ASSISTANT", "markZZer and marker"),
            ("s8", "search_u", 8, "ASSISTANT", "a_b literal and wild card"),
            ("s9", "search_u", 9, "ASSISTANT", "café altitude foobar wild marker"),
            ("s10", "search_u", 10, "ASSISTANT", "café naïve altitude marker"),
        ]
        for event_id, universe, turn, role, content in events:
            duck.append_event(event_id, universe, turn, role, content)
            wal.append_event(event_id, universe, turn, role, content)

        cases: list[tuple[list[str], tuple[str, ...], bool, int]] = [
            (["cafe", "altitude"], ("foobar",), True, 8),
            (["cafe", "altitude"], ("foobar",), False, 8),
            (["foobar", "cafe"], (), True, 2),
            (["foobar", "cafe"], (), False, 8),
            (["cafe", "altitude", "foobar"], ("foobar",), True, 2),
            (["altitude"], ("altitude",), False, 8),
            (["a_b"], (), False, 8),
            (["mark%er"], (), False, 8),
            (["w_ld"], (), False, 8),
            (["zzznomatch"], (), True, 8),
            (["ab", "x"], (), True, 8),
            (["foobar"], (), True, 0),
            ([""], (), True, 8),
        ]
        for terms, priority, exclude, limit in cases:
            duck_hits = duck.search_verbatim(
                "search_u",
                terms,
                limit=limit,
                priority_terms=priority,
                exclude_questions=exclude,
            )
            kronos_hits = wal.search_verbatim(
                "search_u",
                terms,
                limit=limit,
                priority_terms=priority,
                exclude_questions=exclude,
            )
            check(
                [_without(item, "timestamp") for item in duck_hits]
                == [_without(item, "timestamp") for item in kronos_hits],
                f"search parity mismatch terms={terms} priority={priority} "
                f"exclude={exclude} limit={limit}: {kronos_hits}",
            )

        dedup = wal.search_verbatim(
            "search_u", ["altitude"], priority_terms=("ALTITUDE",)
        )
        check(
            all(hit["match_hits"] == 3 for hit in dedup),
            "priority term must win and weigh 3x after dedup",
        )
        priority_hits = wal.search_verbatim(
            "search_u", ["cafe"], priority_terms=("foobar",)
        )
        by_id = {hit["id"]: hit["match_hits"] for hit in priority_hits}
        check(by_id.get("s3") == 3, "priority term match_hits must be 3")
        check(by_id.get("s4") == 3, "priority term match_hits must be 3")
        check(by_id.get("s0") == 1, "generic term match_hits must be 1")
        check(
            wal.search_verbatim("search_u", ["foobar"], limit=-1) == [],
            "negative limit must return []",
        )
        check(
            [
                _without(item, "timestamp")
                for item in wal.search_verbatim(
                    "search_u", ["cafe"], exclude_questions=True
                )
            ]
            == [
                _without(item, "timestamp")
                for item in duck.search_verbatim(
                    "search_u", ["cafe"], exclude_questions=True
                )
            ],
            "question exclusion parity mismatch",
        )
    finally:
        duck.close()


def test_epoch_summaries_parity(wal: KronosEpisodicWAL, workdir: str) -> None:
    duck = EpisodicWAL(os.path.join(workdir, "epochs.duckdb"))
    try:
        seed = [
            ("sum1", "epoch_u", 1, 0, 4, "first", ["a", "b"]),
            ("sum2", "epoch_u", 1, 5, 9, "second", []),
            ("sum3", "epoch_u", 2, 0, 9, "chapter", ["chapter"]),
            ("sum4", "epoch_u", 2, 10, 19, "chapter2", []),
        ]
        for summary_id, universe, level, start, end, summary, entities in seed:
            duck.append_epoch_summary(
                summary_id, universe, level, start, end, summary, entities
            )
            wal.append_epoch_summary(
                summary_id, universe, level, start, end, summary, entities
            )
        check(wal.count_epoch_summaries("epoch_u") == 4, "initial epoch count")
        check(
            wal.count_epoch_summaries("epoch_u", level=1) == 2,
            "initial level=1 count",
        )
        time.sleep(0.005)
        for target in (duck, wal):
            target.append_epoch_summary(
                "sum2",
                "epoch_u",
                1,
                5,
                11,
                "second-replaced",
                ["x", " y "],
            )
        check(wal.count_epoch_summaries("epoch_u") == 4, "overwrite must not add a row")
        check(
            wal.count_epoch_summaries("epoch_u", level=1) == 2,
            "overwrite kept level=1 count",
        )

        for fetch_level in (None, 1, 2):
            duck_rows = duck.fetch_epoch_summaries(
                "epoch_u", level=fetch_level, limit=12
            )
            kronos_rows = wal.fetch_epoch_summaries(
                "epoch_u", level=fetch_level, limit=12
            )
            check(
                [_without(item, "created_at") for item in duck_rows]
                == [_without(item, "created_at") for item in kronos_rows],
                f"epoch fetch parity mismatch level={fetch_level}",
            )
        replaced = wal.fetch_epoch_summaries("epoch_u", level=1)
        by_id = {item["id"]: item for item in replaced}
        check(
            by_id["sum2"]["summary"] == "second-replaced",
            "epoch upsert did not replace the summary",
        )
        check(
            by_id["sum2"]["end_turn"] == 11,
            "epoch upsert did not replace end_turn",
        )
        check(
            by_id["sum2"]["key_entities"] == "x, y",
            "epoch upsert did not replace key_entities",
        )
        check(by_id["sum2"]["created_at"] > 0, "created_at must be positive int")
        duck_limited = [
            _without(item, "created_at")
            for item in duck.fetch_epoch_summaries("epoch_u", limit=2)
        ]
        kronos_limited = [
            _without(item, "created_at")
            for item in wal.fetch_epoch_summaries("epoch_u", limit=2)
        ]
        check(duck_limited == kronos_limited, "epoch limit=2 parity mismatch")
        check(wal.fetch_epoch_summaries("epoch_u", limit=0) == [], "limit=0 -> []")
        check(wal.fetch_epoch_summaries("unknown", limit=12) == [], "unknown universe")
        check(wal.count_epoch_summaries("unknown") == 0, "unknown epoch count")
        check(wal.count_epoch_summaries("epoch_u", level=2) == 2, "level=2 count")
    finally:
        duck.close()


def test_factory_routing(workdir: str, live_dsn: str) -> None:
    saved_backend = os.environ.pop("SYNAP_STORAGE_BACKEND", None)
    saved_dsn = os.environ.pop("SYNAP_KRONOS_DSN", None)
    try:
        default_path = os.path.join(workdir, "factory_default.duckdb")
        wal = open_episodic_wal(default_path)
        try:
            check(isinstance(wal, EpisodicWAL), "default backend must be DuckDB")
            check(os.path.exists(default_path), "default backend must create path")
        finally:
            wal.close()

        os.environ["SYNAP_STORAGE_BACKEND"] = "duckdb"
        explicit_path = os.path.join(workdir, "factory_explicit.duckdb")
        wal = open_episodic_wal(explicit_path)
        try:
            check(isinstance(wal, EpisodicWAL), "explicit duckdb must select DuckDB")
        finally:
            wal.close()

        unknown_path = os.path.join(workdir, "factory_unknown.duckdb")
        os.environ["SYNAP_STORAGE_BACKEND"] = "postgres"
        exc = _expect_error(lambda: open_episodic_wal(unknown_path))
        check(isinstance(exc, ValueError), "unknown backend must raise ValueError")
        check(not os.path.exists(unknown_path), "unknown backend must not create a file")

        os.environ["SYNAP_STORAGE_BACKEND"] = "kronos"
        os.environ.pop("SYNAP_KRONOS_DSN", None)
        missing_path = os.path.join(workdir, "factory_missing_dsn.duckdb")
        exc = _expect_error(lambda: open_episodic_wal(missing_path))
        check(
            isinstance(exc, ValueError),
            "kronos without SYNAP_KRONOS_DSN must raise ValueError",
        )
        check(not os.path.exists(missing_path), "kronos must never create a DuckDB file")

        os.environ["SYNAP_KRONOS_DSN"] = "not-a-postgres-uri"
        invalid_path = os.path.join(workdir, "factory_invalid_dsn.duckdb")
        exc = _expect_error(lambda: open_episodic_wal(invalid_path))
        check(isinstance(exc, ValueError), "invalid DSN must raise ValueError")
        check(not os.path.exists(invalid_path), "invalid DSN must not fall back")

        closed_port = _free_port()
        os.environ["SYNAP_KRONOS_DSN"] = (
            f"postgresql://root:{KRONOS_PASSWORD}@127.0.0.1:{closed_port}/kronos"
        )
        unreachable_path = os.path.join(workdir, "factory_unreachable.duckdb")
        _expect_error(lambda: open_episodic_wal(unreachable_path))
        check(
            not os.path.exists(unreachable_path),
            "unreachable Kronos must not create a DuckDB file",
        )

        # Missing asyncpg must fail closed even when the daemon is live.
        os.environ["SYNAP_KRONOS_DSN"] = live_dsn
        saved_module = sys.modules.get("asyncpg", None)
        had_module = "asyncpg" in sys.modules
        sys.modules["asyncpg"] = None  # type: ignore[assignment]
        try:
            no_asyncpg_path = os.path.join(workdir, "factory_no_asyncpg.duckdb")
            exc = _expect_error(lambda: open_episodic_wal(no_asyncpg_path))
            check(
                "asyncpg" in str(exc).lower(),
                f"missing asyncpg must report the dependency, got {exc!r}",
            )
            check(
                not os.path.exists(no_asyncpg_path),
                "missing asyncpg must not fall back to DuckDB",
            )
        finally:
            if had_module:
                sys.modules["asyncpg"] = saved_module  # type: ignore[assignment]
            else:
                sys.modules.pop("asyncpg", None)

        live_path = os.path.join(workdir, "factory_live.duckdb")
        wal = open_episodic_wal(live_path)
        try:
            check(
                isinstance(wal, KronosEpisodicWAL),
                "kronos backend must return KronosEpisodicWAL",
            )
            check(
                not os.path.exists(live_path),
                "kronos backend must not create a DuckDB file",
            )
            digest = wal.append_event("factory_e", "factory_u", 0, "USER", "factory")
            check(
                digest == hashlib.sha256(b"factory").hexdigest(),
                "factory-opened Kronos WAL append hash mismatch",
            )
        finally:
            wal.close()

        with KronosEpisodicWAL(live_dsn) as context_wal:
            check(
                context_wal.fetch_event("factory_e") is not None,
                "context manager connection did not see the stored event",
            )
        context_wal.close()  # idempotent second close
        exc = _expect_error(lambda: context_wal.count_events())
        check(
            isinstance(exc, RuntimeError),
            "operations after close must raise RuntimeError",
        )
    finally:
        if saved_backend is not None:
            os.environ["SYNAP_STORAGE_BACKEND"] = saved_backend
        else:
            os.environ.pop("SYNAP_STORAGE_BACKEND", None)
        if saved_dsn is not None:
            os.environ["SYNAP_KRONOS_DSN"] = saved_dsn
        else:
            os.environ.pop("SYNAP_KRONOS_DSN", None)


def test_latency_snapshot(
    wal: KronosEpisodicWAL,
    workdir: str,
    server: KronosServer,
) -> None:
    rows = 1000
    universe = "latency_u"
    duck = EpisodicWAL(os.path.join(workdir, "latency.duckdb"))
    try:
        def append_many(target: EpisodicWAL | KronosEpisodicWAL) -> float:
            start = time.perf_counter()
            for i in range(rows):
                role = "USER" if i % 5 == 0 else "ASSISTANT"
                target.append_event(
                    f"lat_{i}",
                    universe,
                    i,
                    role,
                    f"row {i} marker alpha topic{i % 50}",
                )
            return time.perf_counter() - start

        def fetch_event_many(target: EpisodicWAL | KronosEpisodicWAL) -> float:
            start = time.perf_counter()
            for i in range(100):
                target.fetch_event(f"lat_{i}")
            return time.perf_counter() - start

        def fetch_turns_many(target: EpisodicWAL | KronosEpisodicWAL) -> float:
            start = time.perf_counter()
            for _ in range(100):
                target.fetch_turns(universe, limit=50)
            return time.perf_counter() - start

        def search_many(target: EpisodicWAL | KronosEpisodicWAL) -> float:
            start = time.perf_counter()
            for i in range(20):
                target.search_verbatim(
                    universe, ["marker", f"topic{i}"], limit=8
                )
            return time.perf_counter() - start

        results: dict[str, tuple[float, float]] = {}
        for name, operation, count in [
            ("append_event", append_many, rows),
            ("fetch_event", fetch_event_many, 100),
            ("fetch_turns(limit=50)", fetch_turns_many, 100),
            ("search_verbatim", search_many, 20),
        ]:
            duck_elapsed = operation(duck)
            kronos_elapsed = operation(wal)
            results[name] = (
                duck_elapsed / count * 1e6,
                kronos_elapsed / count * 1e6,
            )

        rss_kb = 0
        if server.proc is not None:
            with open(f"/proc/{server.proc.pid}/status", encoding="utf-8") as status:
                for line in status:
                    if line.startswith("VmRSS:"):
                        rss_kb = int(line.split()[1])
                        break
        print("latency snapshot (rows=1000, microseconds/op, lower is better)")
        print(f"{'operation':<24}{'duckdb':>12}{'kronos':>12}")
        for name, (duck_us, kronos_us) in results.items():
            print(f"{name:<24}{duck_us:>12.1f}{kronos_us:>12.1f}")
        print(f"kronos VmRSS: {rss_kb} kB (pid {server.proc.pid if server.proc else '?'})")
        check(rss_kb > 0, "could not read kronos VmRSS")
        check(wal.count_events(universe) == rows, "latency universe count mismatch")
    finally:
        duck.close()


def _run_checks(checks: "list[Callable[[], None]]") -> None:
    for check_call in checks:
        try:
            check_call()
        except AssertionError as error:
            _FAILURES.append(str(error))


def main() -> int:
    workdir = tempfile.mkdtemp(prefix="synap_kronos_tests_")
    server = KronosServer()
    wal: KronosEpisodicWAL | None = None
    try:
        try:
            server.start()
            wal = KronosEpisodicWAL(server.dsn)
        except BaseException as exc:  # noqa: BLE001
            _FAILURES.append(f"startup: {exc}")
            return 1

        _run_checks(
            [
                lambda: test_crud_parity(wal, workdir),
                lambda: test_search_verbatim_parity(wal, workdir),
                lambda: test_epoch_summaries_parity(wal, workdir),
                lambda: test_factory_routing(workdir, server.dsn),
                lambda: test_latency_snapshot(wal, workdir, server),
            ]
        )
    finally:
        if wal is not None:
            wal.close()
        server.stop()
        shutil.rmtree(workdir, ignore_errors=True)

    try:
        orphans = server.orphans()
        check(not orphans, f"orphan kronos processes left: {orphans}")
        check(
            not os.path.exists(server.tmpdir),
            f"temp data dir still exists: {server.tmpdir}",
        )
        print("teardown: zero orphan kronos processes, temp data dir removed")
    except AssertionError as error:
        _FAILURES.append(str(error))

    if _FAILURES:
        print("FAILED:")
        for failure in _FAILURES:
            print(f"  - {failure}")
        return 1
    print("all Kronos episodic WAL checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
