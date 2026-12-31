"""Kronos-backed episodic write-ahead log adapter (opt-in backend).

The public contract mirrors :class:`storage.episodic_log.EpisodicWAL`, but the
statements travel over the PostgreSQL v3 wire protocol to a running
``kronos --serve`` daemon via ``asyncpg``. The synchronous API required by the
ingestion workers is kept on a dedicated background asyncio event-loop thread:
every call submits one coroutine with ``run_coroutine_threadsafe`` and waits for
its result, serialised behind a lock so one ``asyncpg`` connection is never
shared by two concurrent statements.

Fail-closed: importing this module does not require ``asyncpg`` (the DuckDB
backend stays usable without it), but constructing the adapter fails
immediately when ``asyncpg`` is missing, the DSN is invalid or the daemon is
unreachable. There is never a fallback to DuckDB.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import os
import threading
import time
from typing import Any, Callable, Coroutine, Final, Sequence

from .episodic_log import fold_text

__all__ = ["KronosEpisodicWAL"]

_KRONOS_EVENTS_SCHEMA: Final[str] = """
CREATE TABLE IF NOT EXISTS events (
    id VARCHAR PRIMARY KEY,
    universe_id VARCHAR,
    turn_index INTEGER,
    role VARCHAR,
    content TEXT,
    timestamp BIGINT,
    norm_content TEXT
)
"""

_KRONOS_EPOCH_SUMMARIES_SCHEMA: Final[str] = """
CREATE TABLE IF NOT EXISTS epoch_summaries (
    id VARCHAR PRIMARY KEY,
    universe_id VARCHAR,
    level INTEGER,
    start_turn INTEGER,
    end_turn INTEGER,
    summary TEXT,
    key_entities TEXT,
    created_at BIGINT
)
"""


def _translate_placeholders(sql: str) -> str:
    """Translate DuckDB ``?`` placeholders to PostgreSQL ``$1`` style.

    Question marks inside single-quoted literals (for example the ``'%?'``
    interrogative pattern of :meth:`search_verbatim`) stay untouched; SQL
    doubled quotes ``''`` are honoured so the scanner never leaves a literal
    early.
    """
    out: list[str] = []
    index = 0
    i = 0
    size = len(sql)
    in_literal = False
    while i < size:
        char = sql[i]
        if in_literal:
            out.append(char)
            if char == "'":
                if i + 1 < size and sql[i + 1] == "'":
                    out.append(sql[i + 1])
                    i += 2
                    continue
                in_literal = False
            i += 1
            continue
        if char == "'":
            in_literal = True
            out.append(char)
        elif char == "?":
            index += 1
            out.append(f"${index}")
        else:
            out.append(char)
        i += 1
    return "".join(out)


class KronosEpisodicWAL:
    """Append-only episodic log stored in a ``kronos --serve`` daemon.

    One dedicated background event loop owns the single ``asyncpg`` connection.
    All public methods are synchronous, thread-safe and serialised behind a
    lock, matching the semantics of :class:`EpisodicWAL`.
    """

    def __init__(self, dsn: str = "", *, connect_timeout: float = 5.0) -> None:
        if not dsn:
            dsn = os.environ.get("SYNAP_KRONOS_DSN", "").strip()
        if not dsn:
            raise ValueError(
                "SYNAP_KRONOS_DSN must be set when SYNAP_STORAGE_BACKEND=kronos"
            )
        if not dsn.startswith(("postgresql://", "postgres://")):
            raise ValueError("SYNAP_KRONOS_DSN must be a PostgreSQL URI")
        try:
            asyncpg: Any = importlib.import_module("asyncpg")
        except ImportError as exc:  # pragma: no cover - exercised by env matrix
            raise RuntimeError(
                "asyncpg is required for SYNAP_STORAGE_BACKEND=kronos"
            ) from exc

        self.dsn = dsn
        self._connect_timeout = float(connect_timeout)
        self._lock = threading.Lock()
        self._closed = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._conn: Any = None
        self._thread: threading.Thread | None = None

        ready = threading.Event()
        startup: dict[str, Any] = {}

        def runner() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            try:

                async def open_connection() -> Any:
                    conn = await asyncpg.connect(
                        self.dsn,
                        timeout=self._connect_timeout,
                        ssl=False,
                    )
                    try:
                        await conn.execute(_KRONOS_EVENTS_SCHEMA)
                        await conn.execute(_KRONOS_EPOCH_SUMMARIES_SCHEMA)
                    except BaseException:
                        await conn.close()
                        raise
                    return conn

                self._conn = loop.run_until_complete(open_connection())
            except BaseException as exc:
                startup["error"] = exc
                ready.set()
                loop.close()
                return
            ready.set()
            try:
                loop.run_forever()
            finally:
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(
                        asyncio.gather(*pending, return_exceptions=True)
                    )
                loop.close()

        thread = threading.Thread(target=runner, name="kronos-wal", daemon=True)
        self._thread = thread
        thread.start()
        ready.wait()
        if "error" in startup:
            thread.join(timeout=5.0)
            self._loop = None
            self._thread = None
            raise startup["error"]

    # ------------------------------------------------------------------
    # Event-loop bridge
    # ------------------------------------------------------------------
    def _submit(
        self,
        coro_factory: Callable[[], Coroutine[Any, Any, Any]],
    ) -> Any:
        with self._lock:
            if self._closed or self._loop is None or self._conn is None:
                raise RuntimeError("KronosEpisodicWAL is closed")
            future = asyncio.run_coroutine_threadsafe(coro_factory(), self._loop)
            return future.result()

    def _execute(self, sql: str, params: Sequence[Any] = ()) -> None:
        translated = _translate_placeholders(sql)
        bound = tuple(params)

        async def run() -> None:
            await self._conn.execute(translated, *bound)

        self._submit(run)

    def _fetch(self, sql: str, params: Sequence[Any] = ()) -> list[Any]:
        translated = _translate_placeholders(sql)
        bound = tuple(params)

        async def run() -> list[Any]:
            return list(await self._conn.fetch(translated, *bound))

        result: list[Any] = self._submit(run)
        return result

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------
    def append_event(
        self,
        event_id: str,
        universe_id: str,
        turn_index: int,
        role: str,
        content: str,
    ) -> str:
        """Append one conversational turn and return its SHA256 content hash."""
        if not event_id:
            raise ValueError("event_id must be a non-empty string")
        content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
        self._execute(
            """
            INSERT INTO events (id, universe_id, turn_index, role, content, timestamp, norm_content)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                event_id,
                universe_id,
                int(turn_index),
                role,
                content,
                int(time.time() * 1000),
                fold_text(content),
            ],
        )
        return content_hash

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------
    def fetch_turns(self, universe_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """Return the most recent ``limit`` turns of a universe, oldest first."""
        if limit <= 0:
            return []
        rows = self._fetch(
            """
            SELECT id, universe_id, turn_index, role, content, timestamp
            FROM events
            WHERE universe_id = ?
            ORDER BY turn_index DESC
            LIMIT ?
            """,
            [universe_id, int(limit)],
        )
        turns = [
            {
                "id": str(row[0]),
                "universe_id": str(row[1]),
                "turn_index": int(row[2]),
                "role": str(row[3]),
                "content": str(row[4]),
                "timestamp": int(row[5]),
            }
            for row in rows
        ]
        turns.reverse()
        return turns

    def count_events(self, universe_id: str | None = None) -> int:
        """Count stored events, optionally restricted to one universe."""
        if universe_id is None:
            rows = self._fetch("SELECT count(*) FROM events")
        else:
            rows = self._fetch(
                "SELECT count(*) FROM events WHERE universe_id = ?", [universe_id]
            )
        return int(rows[0][0]) if rows else 0

    def fetch_event(self, event_id: str) -> dict[str, Any] | None:
        """Return one stored event by id, or ``None`` when it is not logged yet."""
        if not event_id:
            return None
        rows = self._fetch(
            """
            SELECT id, universe_id, turn_index, role, content, timestamp
            FROM events
            WHERE id = ?
            """,
            [event_id],
        )
        if not rows:
            return None
        row = rows[0]
        return {
            "id": str(row[0]),
            "universe_id": str(row[1]),
            "turn_index": int(row[2]),
            "role": str(row[3]),
            "content": str(row[4]),
            "timestamp": int(row[5]),
        }

    def search_verbatim(
        self,
        universe_id: str,
        terms: Sequence[str],
        limit: int = 8,
        *,
        priority_terms: Sequence[str] = (),
        exclude_questions: bool = True,
    ) -> list[dict[str, Any]]:
        """Retrieve evicted verbatim turns matching any of ``terms``.

        Semantics mirror :meth:`EpisodicWAL.search_verbatim`: ``priority_terms``
        weigh 3x, interrogative USER turns are excluded when
        ``exclude_questions`` is true, matching runs over the folded
        ``norm_content`` with legacy LIKE wildcards preserved, and ties break
        by ``match_hits DESC, turn_index DESC``.
        """
        from .episodic_log import _like_pattern

        cleaned: list[tuple[str, int]] = []
        seen: set[str] = set()
        for raw in priority_terms:
            t = raw.strip()
            low = t.lower()
            if len(t) >= 3 and low not in seen:
                seen.add(low)
                cleaned.append((t, 3))
        for raw in terms:
            t = raw.strip()
            low = t.lower()
            if len(t) >= 3 and low not in seen:
                seen.add(low)
                cleaned.append((t, 1))
        if not cleaned or limit <= 0:
            return []

        folded = [(fold_text(t), w) for t, w in cleaned]
        match_exprs = [
            f"CASE WHEN regexp_matches(norm_content, ?::VARCHAR) THEN {w} ELSE 0 END"
            for _, w in folded
        ]
        where_exprs = ["regexp_matches(norm_content, ?::VARCHAR)" for _ in folded]
        patterns = [_like_pattern(t) for t, _ in folded]
        q_filter = (
            " AND NOT (upper(role) = 'USER' AND (trim(content) LIKE '%?' OR trim(content) LIKE '¿%'))"
            if exclude_questions
            else ""
        )
        sql = (
            f"SELECT id, universe_id, turn_index, role, content, timestamp, "
            f"({' + '.join(match_exprs)}) AS match_hits "
            f"FROM events "
            f"WHERE universe_id = ?{q_filter} AND ({' OR '.join(where_exprs)}) "
            f"ORDER BY match_hits DESC, turn_index DESC "
            f"LIMIT ?"
        )
        params: list[Any] = [*patterns, universe_id, *patterns, int(limit)]
        rows = self._fetch(sql, params)
        return [
            {
                "id": str(row[0]),
                "universe_id": str(row[1]),
                "turn_index": int(row[2]),
                "role": str(row[3]),
                "content": str(row[4]),
                "timestamp": int(row[5]),
                "match_hits": int(row[6]),
            }
            for row in rows
        ]

    def fetch_by_turn_indices(
        self,
        universe_id: str,
        indices: Sequence[int],
    ) -> list[dict[str, Any]]:
        """Hydrate specific verbatim turns by their ``turn_index`` pointers."""
        clean_idx = sorted({int(i) for i in indices if int(i) >= 0})
        if not clean_idx:
            return []
        placeholders = ", ".join("?" for _ in clean_idx)
        sql = (
            f"SELECT id, universe_id, turn_index, role, content, timestamp "
            f"FROM events "
            f"WHERE universe_id = ? AND turn_index IN ({placeholders}) "
            f"ORDER BY turn_index ASC"
        )
        rows = self._fetch(sql, [universe_id, *clean_idx])
        return [
            {
                "id": str(row[0]),
                "universe_id": str(row[1]),
                "turn_index": int(row[2]),
                "role": str(row[3]),
                "content": str(row[4]),
                "timestamp": int(row[5]),
            }
            for row in rows
        ]

    # ------------------------------------------------------------------
    # Hierarchical epoch summaries (Macro-arc memory)
    # ------------------------------------------------------------------
    def append_epoch_summary(
        self,
        summary_id: str,
        universe_id: str,
        level: int,
        start_turn: int,
        end_turn: int,
        summary: str,
        key_entities: Sequence[str] = (),
    ) -> None:
        """Persist a hierarchical epoch summary (level 1 = block, level 2 = macro chapter)."""
        entities_str = ", ".join(str(e).strip() for e in key_entities if str(e).strip())
        values: list[Any] = [
            summary_id,
            universe_id,
            int(level),
            int(start_turn),
            int(end_turn),
            summary,
            entities_str,
            int(time.time() * 1000),
        ]
        # Kronos accepts ``INSERT OR REPLACE`` and replaces every column of
        # the conflicting row (verified live). ``ON CONFLICT (id) DO UPDATE``
        # with bound parameters makes Kronos describe the trailing update
        # parameters as TEXT, so asyncpg rejects the integer bindings.
        self._execute(
            """
            INSERT OR REPLACE INTO epoch_summaries
                (id, universe_id, level, start_turn, end_turn, summary, key_entities, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            values,
        )

    def fetch_epoch_summaries(
        self,
        universe_id: str,
        level: int | None = None,
        limit: int = 12,
    ) -> list[dict[str, Any]]:
        """Return hierarchical epoch summaries for ``universe_id`` in chronological order."""
        if limit <= 0:
            return []
        if level is None:
            rows = self._fetch(
                """
                SELECT id, universe_id, level, start_turn, end_turn, summary, key_entities, created_at
                FROM epoch_summaries
                WHERE universe_id = ?
                ORDER BY level DESC, end_turn DESC
                LIMIT ?
                """,
                [universe_id, int(limit)],
            )
        else:
            rows = self._fetch(
                """
                SELECT id, universe_id, level, start_turn, end_turn, summary, key_entities, created_at
                FROM epoch_summaries
                WHERE universe_id = ? AND level = ?
                ORDER BY end_turn DESC
                LIMIT ?
                """,
                [universe_id, int(level), int(limit)],
            )
        items: list[dict[str, Any]] = [
            {
                "id": str(row[0]),
                "universe_id": str(row[1]),
                "level": int(row[2]),
                "start_turn": int(row[3]),
                "end_turn": int(row[4]),
                "summary": str(row[5]),
                "key_entities": str(row[6]),
                "created_at": int(row[7]),
            }
            for row in rows
        ]
        items.sort(key=lambda item: (int(item["start_turn"]), -int(item["level"])))
        return items

    def count_epoch_summaries(
        self,
        universe_id: str,
        level: int | None = None,
    ) -> int:
        """Count stored epoch summaries for ``universe_id``."""
        if level is None:
            rows = self._fetch(
                "SELECT count(*) FROM epoch_summaries WHERE universe_id = ?",
                [universe_id],
            )
        else:
            rows = self._fetch(
                "SELECT count(*) FROM epoch_summaries WHERE universe_id = ? AND level = ?",
                [universe_id, int(level)],
            )
        return int(rows[0][0]) if rows else 0

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def close(self) -> None:
        """Close the connection, stop the event loop and join its thread."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            loop = self._loop
            conn = self._conn
            thread = self._thread
        if loop is not None and not loop.is_closed():
            try:
                if conn is not None:
                    future = asyncio.run_coroutine_threadsafe(conn.close(), loop)
                    future.result(timeout=5.0)
            except Exception:
                pass
            finally:
                try:
                    loop.call_soon_threadsafe(loop.stop)
                except RuntimeError:
                    pass
        if (
            thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=5.0)
        self._conn = None
        self._loop = None
        self._thread = None

    def __enter__(self) -> "KronosEpisodicWAL":
        return self

    def __exit__(self, *_exc_info: object) -> None:
        self.close()
