"""Second opinion on events: asks the hassnvr detector app (YOLO, a separate add-on on the same machine) whether there
is a person or an animal in the picture. For now the answer only marks the event – nothing is left out or deleted.

A few pictures are taken while the event is young, one at a time, and the first hit ends the search. One event at a time:
when events come faster than the machine can look at them, the extra ones are marked "sprunget".
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import time

import aiohttp

import foscam_events
import go2rtc
import onvif_media

LOG = logging.getLogger("verify")
FRAMES = 6                  # pictures per event at most …
SECONDS = 15                # … and none taken later than this after the event was noticed
PAUSE = float(os.environ.get("HASSNVR_VERIFY_PAUSE", "1"))
WAITING = 3                 # events that may wait for their turn
ZONES_EVERY = 3600
WIDE_ENOUGH = 1200          # a substream at least this wide is used instead of the (heavier) main stream
HITS = {"person": "person", "animal": "dyr", "small_animal": "dyr"}


def default_url() -> str:
    """The detector is in the same repository, so its host name is ours with -detektor added (844b7461-hassnvr-…)."""
    return f"http://{os.environ.get('HOSTNAME', 'hassnvr')}-detektor:8097"


async def ask(http: aiohttp.ClientSession, url: str, jpeg: bytes, cam_id: str, first: bool, blind: dict | None) -> dict:
    """One picture to the detector -> {"dets": [{"group", "class", "score", "box"}],
    "ms", "w": the picture's width, "best": best score of anything alive, "image": only with a hit}."""
    params = {"camera": cam_id, "first": "1" if first else "0"}
    if blind:
        params["zones"] = f"{blind['cols']}x{blind['rows']}:{blind['cells']}"
    async with http.post(f"{url}/detect", params=params, data=jpeg, headers={"Content-Type": "image/jpeg"},
                         timeout=aiohttp.ClientTimeout(total=20)) as r:
        if r.status != 200:
            raise RuntimeError((await r.text())[:120] or f"HTTP {r.status}")
        return await r.json()


class Verifier:
    def __init__(self, get_cfg, store):
        self.get_cfg, self.store = get_cfg, store
        self.use_main: set[str] = set()                         # cameras whose substream turned out to be too small
        self.queue: asyncio.Queue = asyncio.Queue(WAITING)
        self.zones: dict[str, tuple[float, dict | None]] = {}
        self.last_error, self.done, self.ms = "", 0, 0.0

    @property
    def url(self) -> str:
        return self.get_cfg().detector_url or default_url()

    def trigger(self, cam, ev_id: int) -> None:
        if not self.get_cfg().detector or "aidetektor" in (self.store.event(ev_id) or {}).get("source", ""):
            return                                              # switched off, or an AI has already looked
        try:
            self.queue.put_nowait((cam, ev_id, time.time()))
        except asyncio.QueueFull:
            self.store.set_ai(ev_id, "sprunget", {})

    async def run(self, http: aiohttp.ClientSession) -> None:
        while True:
            cam, ev_id, noticed = await self.queue.get()
            try:
                await self._look(http, cam, ev_id, noticed)
                self.last_error = ""
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 – the detector must never disturb events or recording
                msg = "detektoren svarer ikke" if isinstance(exc, (aiohttp.ClientError, asyncio.TimeoutError)) else str(exc)
                if msg != self.last_error:
                    LOG.warning("detector: %s", msg)
                self.last_error = msg
                self.store.set_ai(ev_id, "fejl", {"error": msg})

    async def _blind(self, cam) -> dict | None:
        """The camera's own blind zones, so a waving branch in one does not steal the detector's attention."""
        at, z = self.zones.get(cam.id, (0, None))
        if time.time() - at < ZONES_EVERY:
            return z
        z = None
        try:
            fc = foscam_events.FoscamCamera(cam.id, cam.name, cam.url, cam.onvif_port, None)
            if cam.type == "foscam":
                z = (await fc.motion_config())["zones"]
            elif cam.type == "onvif":
                z = (await onvif_media.motion_settings(fc.host, cam.onvif_port, fc.user, fc.password))["zones"]
        except Exception as exc:  # noqa: BLE001
            LOG.debug("%s: zones: %s", cam.name, exc)
        self.zones[cam.id] = (time.time(), z)
        return z

    async def _frame(self, http: aiohttp.ClientSession, cam) -> bytes | None:
        src = cam.id if cam.id in self.use_main else cam.live_stream
        async with http.get(f"{go2rtc.API}/api/frame.jpeg", params={"src": src, "w": "1280"},
                            timeout=aiohttp.ClientTimeout(total=15)) as r:
            return await r.read() if r.status == 200 else None

    async def _look(self, http: aiohttp.ClientSession, cam, ev_id: int, noticed: float) -> None:
        blind = await self._blind(cam)
        best, n, ms = 0.0, 0, 0.0
        while n < FRAMES and (n == 0 or time.time() - noticed < SECONDS):
            if n:
                await asyncio.sleep(PAUSE)
            try:
                jpeg = await self._frame(http, cam)
            except (aiohttp.ClientError, asyncio.TimeoutError):
                jpeg = None
            if not jpeg:
                break
            res = await ask(http, self.url, jpeg, cam.id, n == 0, blind)
            n += 1
            ms += res["ms"]
            if res.get("w", WIDE_ENOUGH) < WIDE_ENOUGH and cam.live_stream != cam.id:
                self.use_main.add(cam.id)
            hits = [d for d in res["dets"] if d["group"] in HITS]
            if hits:
                d = max(hits, key=lambda x: x["score"])
                self._picture(ev_id, res.get("image"))
                self._finish(ev_id, HITS[d["group"]], {"class": d["class"], "score": d["score"]}, n, ms)
                return
            best = max(best, res.get("best", 0))
        if not n:
            raise RuntimeError("intet billede fra kameraet")
        self._finish(ev_id, "ingen", {"best": best}, n, ms)

    def _finish(self, ev_id: int, state: str, info: dict, n: int, ms: float) -> None:
        self.done, self.ms = self.done + 1, ms / n
        self.store.set_ai(ev_id, state, {**info, "frames": n, "ms": round(ms)})

    def _picture(self, ev_id: int, image: str | None) -> None:
        """The picture with the find takes the place of the event's first picture."""
        rel = (self.store.event(ev_id) or {}).get("snapshot")
        if image and rel:
            path = os.path.join(self.get_cfg().storage_path, rel)
            with open(path + ".tmp", "wb") as fh:
                fh.write(base64.b64decode(image))
            os.replace(path + ".tmp", path)

    def status(self) -> dict:
        on = self.get_cfg().detector
        return {"on": on, "error": self.last_error if on else "", "events": self.done, "ms": round(self.ms),
                "waiting": self.queue.qsize()}


def info(row: dict) -> dict:
    """events.ai_info is JSON in the database."""
    if row.get("ai_info"):
        row["ai_info"] = json.loads(row["ai_info"])
    return row
