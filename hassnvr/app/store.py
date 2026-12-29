"""SQLite index of recorded segments and events (kept in /data, not on the network share)."""
from __future__ import annotations

import json
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS segments (
    id INTEGER PRIMARY KEY,
    camera TEXT NOT NULL,
    start REAL NOT NULL,
    end REAL NOT NULL,
    path TEXT NOT NULL UNIQUE,
    size INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS seg_cam_start ON segments(camera, start);
CREATE INDEX IF NOT EXISTS seg_start ON segments(start);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    camera TEXT NOT NULL,
    label TEXT NOT NULL,
    source TEXT NOT NULL,
    start REAL NOT NULL,
    end REAL,
    snapshot TEXT
);
CREATE INDEX IF NOT EXISTS ev_cam_start ON events(camera, start);
CREATE INDEX IF NOT EXISTS ev_start ON events(start);
"""


class Store:
    def __init__(self, path: str):
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(SCHEMA)
            cols = {r[1] for r in self._db.execute("PRAGMA table_info(events)").fetchall()}
            if "verdict" not in cols:      # 0.16.0: ok/fejl-markering af hændelser
                self._db.execute("ALTER TABLE events ADD COLUMN verdict TEXT")
                self._db.execute("ALTER TABLE events ADD COLUMN verdict_ts REAL")
            if "ai" not in cols:           # 0.22.0: the detector's opinion (verify.py)
                self._db.execute("ALTER TABLE events ADD COLUMN ai TEXT")
                self._db.execute("ALTER TABLE events ADD COLUMN ai_info TEXT")

    def _q(self, sql: str, args=()):
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args).fetchall()]

    def _x(self, sql: str, args=()) -> int:
        with self._lock:
            cur = self._db.execute(sql, args)
            return cur.lastrowid or cur.rowcount

    # segments
    def add_segment(self, camera: str, start: float, end: float, path: str, size: int) -> None:
        self._x("INSERT OR REPLACE INTO segments(camera,start,end,path,size) VALUES(?,?,?,?,?)",
                (camera, start, end, path, size))

    def segments(self, camera: str, start: float, end: float) -> list[dict]:
        return self._q("SELECT start,end,path,size FROM segments WHERE camera=? AND end>=? AND start<=? "
                       "ORDER BY start", (camera, start, end))

    def coverage(self, start: float, end: float, gap: float = 5.0, keep=None) -> list[list[float]]:
        """Merged recording intervals across all cameras (keep(row) filters segments)."""
        rows = self._q("SELECT camera,start,end FROM segments WHERE end>=? AND start<=? ORDER BY start", (start, end))
        if keep:
            rows = [r for r in rows if keep(r)]
        out: list[list[float]] = []
        for r in rows:
            if out and r["start"] <= out[-1][1] + gap:
                out[-1][1] = max(out[-1][1], r["end"])
            else:
                out.append([r["start"], r["end"]])
        return out

    def segment_at(self, camera: str, t: float) -> dict | None:
        rows = self._q("SELECT start,end,path FROM segments WHERE camera=? AND start<=? AND end>? "
                       "ORDER BY start DESC LIMIT 1", (camera, t, t))
        return rows[0] if rows else None

    def oldest_segments(self, limit: int = 200) -> list[dict]:
        return self._q("SELECT id,camera,start,end,path,size FROM segments ORDER BY start LIMIT ?", (limit,))

    def segments_before(self, ts: float, limit: int = 1000) -> list[dict]:
        return self._q("SELECT id,camera,start,end,path,size FROM segments WHERE end<? ORDER BY start LIMIT ?",
                       (ts, limit))

    def segments_for_review(self, camera: str, ended_before: float, ended_after: float) -> list[dict]:
        return self._q("SELECT id,camera,start,end,path,size FROM segments WHERE camera=? AND end<? AND end>=?",
                       (camera, ended_before, ended_after))

    def delete_segment(self, seg_id: int) -> None:
        self._x("DELETE FROM segments WHERE id=?", (seg_id,))

    def segment_count(self) -> int:
        return self._q("SELECT COUNT(*) AS n FROM segments")[0]["n"]

    def camera_stats(self) -> dict[str, dict]:
        rows = self._q("SELECT camera, MIN(start) AS first, MAX(end) AS last, SUM(size) AS bytes, COUNT(*) AS n "
                       "FROM segments GROUP BY camera")
        return {r["camera"]: r for r in rows}

    def days(self, camera: str) -> list[float]:
        rows = self._q("SELECT DISTINCT CAST(start/3600 AS INTEGER) AS h FROM segments WHERE camera=?", (camera,))
        return sorted(r["h"] * 3600 for r in rows)

    def rename_camera(self, old: str, new: str) -> None:
        self._x("UPDATE segments SET camera=? WHERE camera=?", (new, old))
        self._x("UPDATE events SET camera=? WHERE camera=?", (new, old))

    # events
    def open_event(self, camera: str, label: str, source: str, start: float) -> int:
        return self._x("INSERT INTO events(camera,label,source,start) VALUES(?,?,?,?)",
                       (camera, label, source, start))

    def close_event(self, ev_id: int, end: float) -> None:
        self._x("UPDATE events SET end=? WHERE id=?", (end, ev_id))

    def close_dangling(self, now: float) -> None:
        self._x("UPDATE events SET end=start+1 WHERE end IS NULL AND start<?", (now,))

    def set_snapshot(self, ev_id: int, path: str) -> None:
        self._x("UPDATE events SET snapshot=? WHERE id=?", (path, ev_id))

    def set_verdict(self, ev_id: int, verdict: str | None, ts: float) -> bool:
        """verdict: 'ok', 'fail' or None (unmarked). Returns False if the event does not exist."""
        return self._x("UPDATE events SET verdict=?, verdict_ts=? WHERE id=?",
                       (verdict, ts if verdict else None, ev_id)) > 0

    def set_ai(self, ev_id: int, state: str, info: dict) -> None:
        """state: person, dyr, ingen, sprunget or fejl."""
        self._x("UPDATE events SET ai=?, ai_info=? WHERE id=?", (state, json.dumps(info), ev_id))

    def event(self, ev_id: int) -> dict | None:
        rows = self._q("SELECT * FROM events WHERE id=?", (ev_id,))
        return rows[0] if rows else None

    def event_near(self, camera: str, t: float, window: float = 120.0) -> dict | None:
        """The event of a camera whose start is closest to t (within window seconds)."""
        rows = self._q("SELECT * FROM events WHERE camera=? AND start BETWEEN ? AND ? ORDER BY ABS(start-?) LIMIT 1",
                       (camera, t - window, t + window, t))
        return rows[0] if rows else None

    def events(self, camera: str | None, start: float, end: float, limit: int = 500) -> list[dict]:
        if camera:
            return self._q("SELECT * FROM events WHERE camera=? AND start<=? AND COALESCE(end,?)>=? "
                           "ORDER BY start DESC LIMIT ?", (camera, end, time.time(), start, limit))
        return self._q("SELECT * FROM events WHERE start<=? AND COALESCE(end,?)>=? ORDER BY start DESC LIMIT ?",
                       (end, time.time(), start, limit))

    def has_event_overlap(self, camera: str, start: float, end: float, pre: float, post: float) -> bool:
        rows = self._q("SELECT 1 FROM events WHERE camera=? AND start-?<=? AND COALESCE(end,?)+?>=? LIMIT 1",
                       (camera, pre, end, time.time() + 10**6, post, start))
        return bool(rows)

    def delete_events_before(self, ts: float) -> list[dict]:
        rows = self._q("SELECT id,snapshot FROM events WHERE COALESCE(end,start)<?", (ts,))
        self._x("DELETE FROM events WHERE COALESCE(end,start)<?", (ts,))
        return rows
