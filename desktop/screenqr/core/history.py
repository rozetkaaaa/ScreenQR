"""SQLite WAL-backed local scan history store for ScreenQR.

Provides thread-safe persistent scan history with:
- SQLite Write-Ahead Logging (WAL) for low-latency, crash-safe writes
- Automatic privacy protection skipping ``payload.is_sensitive`` (e.g. 2FA/OTP)
  unless ``save_sensitive=True``
- Pinning support so pinned items stay at the top and survive FIFO pruning and
  default ``clear(keep_pinned=True)``
- Full Unicode (including Cyrillic) case-insensitive search
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import threading
from typing import Any

from screenqr.contracts import HistoryEntry, ParsedPayload, PayloadKind, RiskLevel
from screenqr.core.config import get_config_dir

HISTORY_FILENAME = "history.db"


def _unicode_casefold(value: Any) -> Any:
    if isinstance(value, str):
        return value.casefold()
    return value


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class HistoryStore:
    """Thread-safe SQLite WAL scan history store."""

    def __init__(self, db_path: Path | str | None = None, max_items: int = 200) -> None:
        if db_path is None:
            resolved = get_config_dir(create=True) / HISTORY_FILENAME
            self._is_memory = False
        elif str(db_path) == ":memory:":
            resolved = Path(":memory:")
            self._is_memory = True
        else:
            resolved = Path(db_path).expanduser()
            resolved.parent.mkdir(parents=True, exist_ok=True)
            self._is_memory = False

        self.db_path: Path = resolved
        self.max_items: int = max(1, int(max_items))
        self._lock = threading.RLock()
        self._closed = False

        self._conn = sqlite3.connect(
            str(self.db_path),
            timeout=10.0,
            check_same_thread=False,
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.create_function("LOWER_U", 1, _unicode_casefold)
        self._initialize()

    def _initialize(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            if not self._is_memory:
                cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute("PRAGMA synchronous=NORMAL;")
            cur.execute("PRAGMA busy_timeout=5000;")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS scan_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp_iso TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    raw_text TEXT NOT NULL,
                    title TEXT NOT NULL,
                    subtitle TEXT NOT NULL,
                    risk_level TEXT NOT NULL DEFAULT 'safe',
                    pinned INTEGER NOT NULL DEFAULT 0
                );
                """
            )
            cur.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_scan_history_pinned_id
                    ON scan_history (pinned DESC, id DESC);
                """
            )
            cur.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_scan_history_ts
                    ON scan_history (timestamp_iso DESC);
                """
            )
            self._conn.commit()

    def __enter__(self) -> "HistoryStore":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("HistoryStore connection is closed")

    @staticmethod
    def _row_to_entry(row: sqlite3.Row) -> HistoryEntry:
        kind: PayloadKind = row["kind"]
        risk: RiskLevel = row["risk_level"]
        return HistoryEntry(
            id=int(row["id"]),
            timestamp_iso=str(row["timestamp_iso"]),
            kind=kind,
            raw_text=str(row["raw_text"]),
            title=str(row["title"]),
            subtitle=str(row["subtitle"]),
            risk_level=risk,
            pinned=bool(row["pinned"]),
        )

    def journal_mode(self) -> str:
        """Return active SQLite journal mode (``wal`` for file-backed DBs)."""
        with self._lock:
            self._ensure_open()
            row = self._conn.execute("PRAGMA journal_mode;").fetchone()
            return str(row[0]).lower() if row else ""

    def add(
        self,
        payload: ParsedPayload,
        save_sensitive: bool = False,
        timestamp_iso: str | None = None,
        pinned: bool = False,
    ) -> HistoryEntry | None:
        """Insert a scanned payload into history.

        Skips sensitive payloads (``payload.is_sensitive == True``, such as 2FA/OTP)
        unless ``save_sensitive=True``. Prunes oldest unpinned entries to stay
        within ``self.max_items``.
        """
        if payload.is_sensitive and not save_sensitive:
            return None

        ts = timestamp_iso or datetime.now(timezone.utc).isoformat(timespec="seconds")
        pin_int = 1 if pinned else 0

        with self._lock:
            self._ensure_open()
            cur = self._conn.execute(
                """
                INSERT INTO scan_history
                    (timestamp_iso, kind, raw_text, title, subtitle, risk_level, pinned)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    payload.kind,
                    payload.raw,
                    payload.title,
                    payload.subtitle,
                    payload.risk_level,
                    pin_int,
                ),
            )
            new_id = int(cur.lastrowid)
            self._prune_locked(exclude_id=new_id)
            self._conn.commit()

            return HistoryEntry(
                id=new_id,
                timestamp_iso=ts,
                kind=payload.kind,
                raw_text=payload.raw,
                title=payload.title,
                subtitle=payload.subtitle,
                risk_level=payload.risk_level,
                pinned=bool(pin_int),
            )

    def _prune_locked(self, exclude_id: int | None = None) -> int:
        """Evict oldest unpinned entries when total rows exceed ``max_items``."""
        row = self._conn.execute("SELECT COUNT(*) FROM scan_history").fetchone()
        total = int(row[0]) if row else 0
        overflow = total - self.max_items
        if overflow <= 0:
            return 0

        if exclude_id is not None:
            cur = self._conn.execute(
                """
                DELETE FROM scan_history
                WHERE id IN (
                    SELECT id FROM scan_history
                    WHERE pinned = 0 AND id != ?
                    ORDER BY id ASC
                    LIMIT ?
                )
                """,
                (exclude_id, overflow),
            )
        else:
            cur = self._conn.execute(
                """
                DELETE FROM scan_history
                WHERE id IN (
                    SELECT id FROM scan_history
                    WHERE pinned = 0
                    ORDER BY id ASC
                    LIMIT ?
                )
                """,
                (overflow,),
            )
        return int(cur.rowcount or 0)

    def get(self, entry_id: int) -> HistoryEntry | None:
        """Return a single history entry by ID, or ``None`` if absent."""
        with self._lock:
            self._ensure_open()
            row = self._conn.execute(
                "SELECT * FROM scan_history WHERE id = ?",
                (int(entry_id),),
            ).fetchone()
            return self._row_to_entry(row) if row is not None else None

    def list_recent(
        self,
        limit: int = 50,
        query: str | None = None,
        kind: PayloadKind | None = None,
        pinned_only: bool = False,
    ) -> list[HistoryEntry]:
        """List recent history entries (pinned first, then newest first).

        Supports Unicode case-insensitive substring search via ``query`` across
        ``raw_text``, ``title``, ``subtitle``, and ``kind``.
        """
        limit = max(1, int(limit))
        clauses: list[str] = []
        params: list[Any] = []

        if pinned_only:
            clauses.append("pinned = 1")

        if kind is not None:
            clauses.append("kind = ?")
            params.append(kind)

        if query is not None and query.strip():
            pattern = f"%{_escape_like(query.strip().casefold())}%"
            clauses.append(
                "("
                "LOWER_U(raw_text) LIKE ? ESCAPE '\\' "
                "OR LOWER_U(title) LIKE ? ESCAPE '\\' "
                "OR LOWER_U(subtitle) LIKE ? ESCAPE '\\' "
                "OR LOWER_U(kind) LIKE ? ESCAPE '\\'"
                ")"
            )
            params.extend([pattern, pattern, pattern, pattern])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT * FROM scan_history
            {where_sql}
            ORDER BY pinned DESC, id DESC
            LIMIT ?
        """
        params.append(limit)

        with self._lock:
            self._ensure_open()
            rows = self._conn.execute(sql, params).fetchall()
            return [self._row_to_entry(r) for r in rows]

    def toggle_pin(self, entry_id: int) -> bool | None:
        """Toggle the pinned state of ``entry_id``.

        Returns the new boolean pinned state, or ``None`` if ``entry_id`` does not exist.
        """
        with self._lock:
            self._ensure_open()
            row = self._conn.execute(
                "SELECT pinned FROM scan_history WHERE id = ?",
                (int(entry_id),),
            ).fetchone()
            if row is None:
                return None
            new_val = 0 if int(row["pinned"]) else 1
            self._conn.execute(
                "UPDATE scan_history SET pinned = ? WHERE id = ?",
                (new_val, int(entry_id)),
            )
            self._conn.commit()
            return bool(new_val)

    def set_pinned(self, entry_id: int, pinned: bool) -> bool:
        """Explicitly set pinned state of ``entry_id``. Returns True if updated."""
        with self._lock:
            self._ensure_open()
            cur = self._conn.execute(
                "UPDATE scan_history SET pinned = ? WHERE id = ?",
                (1 if pinned else 0, int(entry_id)),
            )
            self._conn.commit()
            return (cur.rowcount or 0) > 0

    def delete(self, entry_id: int) -> bool:
        """Delete a single entry by ID. Returns ``True`` if a row was removed."""
        with self._lock:
            self._ensure_open()
            cur = self._conn.execute(
                "DELETE FROM scan_history WHERE id = ?",
                (int(entry_id),),
            )
            self._conn.commit()
            return (cur.rowcount or 0) > 0

    def clear(self, keep_pinned: bool = True) -> int:
        """Delete history entries. Keeps pinned entries by default.

        Returns the number of removed entries.
        """
        with self._lock:
            self._ensure_open()
            if keep_pinned:
                cur = self._conn.execute("DELETE FROM scan_history WHERE pinned = 0")
            else:
                cur = self._conn.execute("DELETE FROM scan_history")
            self._conn.commit()
            return int(cur.rowcount or 0)

    def count(self, include_pinned: bool = True) -> int:
        """Return total number of stored entries."""
        with self._lock:
            self._ensure_open()
            if include_pinned:
                row = self._conn.execute("SELECT COUNT(*) FROM scan_history").fetchone()
            else:
                row = self._conn.execute(
                    "SELECT COUNT(*) FROM scan_history WHERE pinned = 0"
                ).fetchone()
            return int(row[0]) if row else 0

    def close(self) -> None:
        """Close the underlying SQLite connection safely (idempotent)."""
        with self._lock:
            if not self._closed:
                self._closed = True
                try:
                    self._conn.close()
                except sqlite3.Error:
                    pass
