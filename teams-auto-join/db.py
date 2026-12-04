from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DEFAULT_DB_PATH = DATA_DIR / "meetings.db"

VALID_RECURRENCES = {"none", "daily", "weekdays", "weekly"}
VALID_STATUSES = {"scheduled", "joining", "joined", "completed", "failed", "cancelled"}
VALID_JOIN_MODES = {"id", "url"}


def now_local_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class MeetingDB:
    def __init__(self, db_path: Path = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS meetings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    join_mode TEXT NOT NULL DEFAULT 'id',
                    url TEXT NOT NULL DEFAULT '',
                    meeting_code TEXT NOT NULL DEFAULT '',
                    passcode TEXT NOT NULL DEFAULT '',
                    start_time TEXT NOT NULL,
                    end_time TEXT,
                    join_early_minutes INTEGER NOT NULL DEFAULT 1,
                    recurrence TEXT NOT NULL DEFAULT 'none',
                    status TEXT NOT NULL DEFAULT 'scheduled',
                    status_message TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            # Migrate older databases if needed
            existing_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(meetings)").fetchall()
            }
            if "join_mode" not in existing_cols:
                conn.execute("ALTER TABLE meetings ADD COLUMN join_mode TEXT NOT NULL DEFAULT 'url'")
            if "meeting_code" not in existing_cols:
                conn.execute("ALTER TABLE meetings ADD COLUMN meeting_code TEXT NOT NULL DEFAULT ''")
            if "passcode" not in existing_cols:
                conn.execute("ALTER TABLE meetings ADD COLUMN passcode TEXT NOT NULL DEFAULT ''")

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    meeting_id INTEGER,
                    level TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )

    def reset_stale_active_meetings(self) -> int:
        ts = now_local_str()
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE meetings
                SET status = 'completed',
                    status_message = '서버 재시작으로 이전 세션이 종료 처리되었습니다.',
                    updated_at = ?
                WHERE status IN ('joining', 'joined')
                """,
                (ts,),
            )
            return cur.rowcount

    def create_meeting(
        self,
        title: str,
        start_time: str,
        join_mode: str = "id",
        url: str = "",
        meeting_code: str = "",
        passcode: str = "",
        end_time: str | None = None,
        join_early_minutes: int = 1,
        recurrence: str = "none",
    ) -> dict[str, Any]:
        ts = now_local_str()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO meetings (
                    title, join_mode, url, meeting_code, passcode,
                    start_time, end_time,
                    join_early_minutes, recurrence, status, status_message,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'scheduled', '예약됨', ?, ?)
                """,
                (
                    title,
                    join_mode,
                    url,
                    meeting_code,
                    passcode,
                    start_time,
                    end_time,
                    join_early_minutes,
                    recurrence,
                    ts,
                    ts,
                ),
            )
            meeting_id = cur.lastrowid
        self.add_log("INFO", f"회의 예약 등록: [{title}] ({start_time})", meeting_id)
        return self.get_meeting(int(meeting_id))  # type: ignore[return-value]

    def get_meeting(self, meeting_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM meetings WHERE id = ?", (meeting_id,)).fetchone()
            return dict(row) if row else None

    def list_meetings(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM meetings
                ORDER BY
                    CASE status
                        WHEN 'joined' THEN 0
                        WHEN 'joining' THEN 1
                        WHEN 'scheduled' THEN 2
                        WHEN 'failed' THEN 3
                        WHEN 'completed' THEN 4
                        ELSE 5
                    END,
                    start_time ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def get_due_meetings(self, reference_dt: datetime | None = None) -> list[dict[str, Any]]:
        now = reference_dt or datetime.now()
        due: list[dict[str, Any]] = []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM meetings WHERE status = 'scheduled' ORDER BY start_time ASC"
            ).fetchall()
        for row in rows:
            item = dict(row)
            try:
                start_dt = datetime.fromisoformat(item["start_time"])
            except ValueError:
                continue
            trigger_dt = start_dt - timedelta(minutes=int(item["join_early_minutes"]))
            # Avoid auto-joining meetings that were scheduled far in the past (> 3 hours ago)
            stale_cutoff = start_dt + timedelta(hours=3)
            if item["end_time"]:
                try:
                    stale_cutoff = datetime.fromisoformat(item["end_time"])
                except ValueError:
                    pass
            if trigger_dt <= now < stale_cutoff:
                due.append(item)
        return due

    def update_status(self, meeting_id: int, status: str, message: str = "") -> dict[str, Any] | None:
        if status not in VALID_STATUSES:
            raise ValueError(f"Invalid status: {status}")
        ts = now_local_str()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE meetings
                SET status = ?, status_message = ?, updated_at = ?
                WHERE id = ?
                """,
                (status, message, ts, meeting_id),
            )
        return self.get_meeting(meeting_id)

    def delete_meeting(self, meeting_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM meetings WHERE id = ?", (meeting_id,))
            return cur.rowcount > 0

    def schedule_next_recurrence(self, meeting: dict[str, Any]) -> dict[str, Any] | None:
        recurrence = meeting.get("recurrence", "none")
        if recurrence == "none":
            return None
        try:
            start_dt = datetime.fromisoformat(meeting["start_time"])
        except ValueError:
            return None

        if recurrence == "daily":
            delta = timedelta(days=1)
        elif recurrence == "weekly":
            delta = timedelta(weeks=1)
        elif recurrence == "weekdays":
            # Mon-Thu -> +1 day, Fri -> +3 days, Sat -> +2 days, Sun -> +1 day
            wd = start_dt.weekday()
            if wd == 4:
                delta = timedelta(days=3)
            elif wd == 5:
                delta = timedelta(days=2)
            else:
                delta = timedelta(days=1)
        else:
            return None

        next_start = (start_dt + delta).strftime("%Y-%m-%dT%H:%M")
        next_end: str | None = None
        if meeting.get("end_time"):
            try:
                end_dt = datetime.fromisoformat(meeting["end_time"])
                next_end = (end_dt + delta).strftime("%Y-%m-%dT%H:%M")
            except ValueError:
                next_end = None

        return self.create_meeting(
            title=meeting["title"],
            start_time=next_start,
            join_mode=meeting.get("join_mode", "id"),
            url=meeting.get("url", ""),
            meeting_code=meeting.get("meeting_code", ""),
            passcode=meeting.get("passcode", ""),
            end_time=next_end,
            join_early_minutes=int(meeting.get("join_early_minutes", 1)),
            recurrence=recurrence,
        )

    def add_log(self, level: str, message: str, meeting_id: int | None = None) -> None:
        ts = now_local_str()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO logs (meeting_id, level, message, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (meeting_id, level, message, ts),
            )
            # Keep last 200 log entries
            conn.execute(
                """
                DELETE FROM logs
                WHERE id NOT IN (
                    SELECT id FROM logs ORDER BY id DESC LIMIT 200
                )
                """
            )

    def list_logs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM logs ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]
