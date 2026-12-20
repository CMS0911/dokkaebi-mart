"""SQLite memory for Dokkaebi Mart.

What is stored (privacy-first):
- a peppered SHA-256 hash of the caller's number — never the number itself
- the caller's tab: nickname, last order and one short note (3 lines)
- one anonymous receipt line per call for the public 「새벽 장부」
- a counter of crisis-guardrail hits (no transcript)

`forget_caller()` deletes everything tied to a caller hash (the 「잊어 줘」 tool).
"""

from __future__ import annotations

import hashlib
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

KST = timezone(timedelta(hours=9))


def now_kst() -> datetime:
    return datetime.now(KST)


def iso(dt: datetime | None = None) -> str:
    return (dt or now_kst()).astimezone(KST).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str = "data/dokkaebi.sqlite3", pepper: str = "dokkaebi-mart-dev-pepper-change-me"):
        self.path = path
        self.pepper = pepper
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._migrate()

    # ------------------------------------------------------------------ setup
    def _migrate(self) -> None:
        with self._lock:
            self._db.executescript(
                """
                CREATE TABLE IF NOT EXISTS callers (
                    caller_hash TEXT PRIMARY KEY,
                    nickname    TEXT NOT NULL DEFAULT '',
                    last_order  TEXT NOT NULL DEFAULT '',
                    next_note   TEXT NOT NULL DEFAULT '',
                    call_count  INTEGER NOT NULL DEFAULT 0,
                    first_seen  TEXT NOT NULL DEFAULT '',
                    last_seen   TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS calls (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    caller_hash TEXT NOT NULL,
                    started_at  TEXT NOT NULL,
                    ended_at    TEXT NOT NULL DEFAULT '',
                    lang        TEXT NOT NULL DEFAULT 'ko-KR',
                    turns       INTEGER NOT NULL DEFAULT 0,
                    outcome     TEXT NOT NULL DEFAULT 'normal',
                    summary     TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS ledger (
                    id         INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    line_ko    TEXT NOT NULL DEFAULT '',
                    line_en    TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS safety_events (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at  TEXT NOT NULL,
                    caller_hash TEXT NOT NULL,
                    category    TEXT NOT NULL
                );
                """
            )
            self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ----------------------------------------------------------------- callers
    def hash_caller(self, phone: str) -> str:
        """Peppered SHA-256 of a caller number. The number is never stored."""
        raw = f"{self.pepper}:{(phone or '').strip()}".encode("utf-8")
        return hashlib.sha256(raw).hexdigest()[:16]

    def get_caller(self, caller_hash: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM callers WHERE caller_hash = ?", (caller_hash,)
            ).fetchone()
        return dict(row) if row else None

    def save_memory(
        self,
        caller_hash: str,
        *,
        nickname: str | None = None,
        last_order: str | None = None,
        next_note: str | None = None,
    ) -> dict[str, Any]:
        """Merge a three-line memory into the caller's tab (empty values are ignored)."""
        cur = self.get_caller(caller_hash) or {
            "caller_hash": caller_hash,
            "nickname": "",
            "last_order": "",
            "next_note": "",
            "call_count": 0,
            "first_seen": "",
            "last_seen": "",
        }
        merged = {
            "nickname": (nickname or "").strip()[:40] or cur["nickname"],
            "last_order": (last_order or "").strip()[:120] or cur["last_order"],
            "next_note": (next_note or "").strip()[:200] or cur["next_note"],
        }
        ts = iso()
        with self._lock:
            self._db.execute(
                """
                INSERT INTO callers (caller_hash, nickname, last_order, next_note, call_count, first_seen, last_seen)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(caller_hash) DO UPDATE SET
                    nickname = excluded.nickname,
                    last_order = excluded.last_order,
                    next_note = excluded.next_note
                """,
                (
                    caller_hash,
                    merged["nickname"],
                    merged["last_order"],
                    merged["next_note"],
                    cur["call_count"],
                    cur["first_seen"] or ts,
                    cur["last_seen"] or ts,
                ),
            )
            self._db.commit()
        row = self.get_caller(caller_hash) or {}
        return row

    def forget_caller(self, caller_hash: str) -> None:
        """Delete everything tied to this caller hash."""
        with self._lock:
            self._db.execute("DELETE FROM callers WHERE caller_hash = ?", (caller_hash,))
            self._db.execute("DELETE FROM calls WHERE caller_hash = ?", (caller_hash,))
            self._db.execute("DELETE FROM safety_events WHERE caller_hash = ?", (caller_hash,))
            self._db.commit()

    # ------------------------------------------------------------------- calls
    def note_call_start(self, caller_hash: str, lang: str = "ko-KR") -> int:
        ts = iso()
        with self._lock:
            row = self._db.execute(
                "SELECT call_count, first_seen FROM callers WHERE caller_hash = ?", (caller_hash,)
            ).fetchone()
            if row is None:
                self._db.execute(
                    "INSERT INTO callers (caller_hash, call_count, first_seen, last_seen) VALUES (?, 1, ?, ?)",
                    (caller_hash, ts, ts),
                )
            else:
                self._db.execute(
                    "UPDATE callers SET call_count = call_count + 1, last_seen = ? WHERE caller_hash = ?",
                    (ts, caller_hash),
                )
            cur = self._db.execute(
                "INSERT INTO calls (caller_hash, started_at, lang) VALUES (?, ?, ?)",
                (caller_hash, ts, lang),
            )
            self._db.commit()
            return int(cur.lastrowid)

    def note_call_end(
        self, call_id: int, *, outcome: str = "normal", turns: int = 0, summary: str = ""
    ) -> None:
        with self._lock:
            self._db.execute(
                "UPDATE calls SET ended_at = ?, outcome = ?, turns = ?, summary = ? WHERE id = ?",
                (iso(), outcome, turns, summary[:500], call_id),
            )
            self._db.commit()

    # ------------------------------------------------------------------ ledger
    def add_ledger(self, *, line_ko: str = "", line_en: str = "") -> dict[str, Any]:
        ts = iso()
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO ledger (created_at, line_ko, line_en) VALUES (?, ?, ?)",
                (ts, line_ko.strip()[:200], line_en.strip()[:200]),
            )
            self._db.commit()
            new_id = int(cur.lastrowid)
        return {"id": new_id, "created_at": ts, "line_ko": line_ko.strip()[:200], "line_en": line_en.strip()[:200]}

    def recent_ledger(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, created_at, line_ko, line_en FROM ledger ORDER BY id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------ safety
    def add_safety_event(self, caller_hash: str, category: str) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO safety_events (created_at, caller_hash, category) VALUES (?, ?, ?)",
                (iso(), caller_hash, category[:40]),
            )
            self._db.commit()

    def stats(self) -> dict[str, int]:
        with self._lock:
            callers = self._db.execute("SELECT COUNT(*) FROM callers").fetchone()[0]
            calls = self._db.execute("SELECT COUNT(*) FROM calls").fetchone()[0]
            ledger = self._db.execute("SELECT COUNT(*) FROM ledger").fetchone()[0]
            safety = self._db.execute("SELECT COUNT(*) FROM safety_events").fetchone()[0]
        return {"callers": callers, "calls": calls, "ledger_lines": ledger, "safety_events": safety}
