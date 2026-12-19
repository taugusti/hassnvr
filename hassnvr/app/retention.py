"""Deletes old recordings: by age, by disk usage and (for event-only cameras) segments without events."""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import time

from recorder import enforce_cache_limit
from settings import Settings
from store import Store

LOG = logging.getLogger("retention")


def disk_usage(path: str) -> dict:
    try:
        u = shutil.disk_usage(path)
    except OSError:
        return {"total": 0, "used": 0, "free": 0, "percent": 0.0, "ok": False}
    pct = 100.0 * u.used / u.total if u.total else 0.0
    return {"total": u.total, "used": u.used, "free": u.free, "percent": round(pct, 1), "ok": True}


def _remove(storage: str, rel: str) -> None:
    p = os.path.join(storage, rel)
    try:
        os.unlink(p)
    except FileNotFoundError:
        pass
    d = os.path.dirname(p)
    try:
        if not os.listdir(d):
            os.rmdir(d)
    except OSError:
        pass


def run_once(settings: Settings, store: Store, now: float | None = None) -> dict:
    now = now or time.time()
    storage = settings.storage_path
    removed = {"age": 0, "disk": 0, "no_event": 0, "events": 0}

    # 1. age
    cutoff = now - settings.retention_days * 86400
    while True:
        rows = store.segments_before(cutoff, 500)
        if not rows:
            break
        for r in rows:
            _remove(storage, r["path"])
            store.delete_segment(r["id"])
            removed["age"] += 1

    # 2. event-only cameras: drop segments with no event nearby once the post window has passed
    grace = settings.post_event_seconds + settings.segment_seconds + 30
    for cam in settings.cameras:
        if cam.record != "events":
            continue
        for r in store.segments_for_review(cam.id, now - grace, now - 3 * 3600):
            if not store.has_event_overlap(cam.id, r["start"], r["end"],
                                           settings.pre_event_seconds, settings.post_event_seconds):
                _remove(storage, r["path"])
                store.delete_segment(r["id"])
                removed["no_event"] += 1

    # 3. disk usage
    usage = disk_usage(storage)
    if usage["ok"] and usage["percent"] > settings.max_disk_percent:
        target = settings.max_disk_percent - 2
        to_free = usage["used"] - usage["total"] * target / 100.0
        while to_free > 0:
            rows = store.oldest_segments(200)
            if not rows:
                break
            for r in rows:
                _remove(storage, r["path"])
                store.delete_segment(r["id"])
                to_free -= r["size"]
                removed["disk"] += 1
                if to_free <= 0:
                    break

    # 4. events older than the oldest recording we keep
    for ev in store.delete_events_before(cutoff):
        if ev.get("snapshot"):
            _remove(storage, ev["snapshot"])
        removed["events"] += 1

    enforce_cache_limit()
    if any(removed.values()):
        LOG.info("retention: removed %s", removed)
    return removed


async def loop(get_settings, store: Store, interval: int = 60) -> None:
    while True:
        try:
            await asyncio.to_thread(run_once, get_settings(), store)
        except Exception as exc:  # noqa: BLE001
            LOG.exception("retention failed: %s", exc)
        await asyncio.sleep(interval)
