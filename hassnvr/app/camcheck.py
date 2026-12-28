"""Checks that each camera delivers video and reports the result as a Home Assistant notification.

A notification is sent when a camera's result changes (e.g. a camera was just added, or its password
was wrong and is now right), so adding a camera gives a clear ✅ / ❌ in Home Assistant.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re

import aiohttp

from settings import Settings, host_of

LOG = logging.getLogger("camcheck")
STATE_FILE = os.path.join(os.environ.get("HASSNVR_DATA", "/data"), "camcheck.json")
NOTIFY_URL = os.environ.get("HASSNVR_SUPERVISOR", "http://supervisor") + "/core/api/services/persistent_notification/create"
NOTIFICATION_ID = "hassnvr_cameras"


def explain(stderr: str) -> str:
    s = stderr.lower()
    if "401" in s or "unauthorized" in s:
        return "forkert brugernavn eller kodeord"
    if "404" in s or "not found" in s:
        return "forkert stream-sti – tjek 'type' (eller url)"
    if "connection refused" in s:
        return "kameraet afviser forbindelsen på RTSP-porten"
    if "timed out" in s or "timeout" in s or "no route" in s or "unreachable" in s:
        return "kameraet svarer ikke (slukket, forkert IP eller netværk)"
    if not s.strip():
        return "intet svar fra kameraet"
    line = [x for x in stderr.strip().splitlines() if x.strip()][-1]
    return re.sub(r"rtsp://[^ ]+", "rtsp://…", line)[:160]


async def probe(url: str) -> dict:
    """ffprobe the camera directly, so its own error (401, 404, refused …) is visible."""
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffprobe", "-v", "error", "-rtsp_transport", "tcp", "-timeout", "20000000",
            "-select_streams", "v:0", "-show_entries", "stream=codec_name,width,height",
            "-of", "json", url,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(proc.communicate(), 40)
    except asyncio.TimeoutError:
        return {"ok": False, "error": "kameraet svarer ikke (timeout)"}
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    try:
        streams = json.loads(out or b"{}").get("streams") or []
    except ValueError:
        streams = []
    if streams:
        s = streams[0]
        return {"ok": True, "codec": s.get("codec_name", "?"), "width": s.get("width"), "height": s.get("height")}
    return {"ok": False, "error": explain(err.decode(errors="replace"))}


class CamCheck:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.results: dict[str, dict] = {}

    def _load(self) -> dict:
        try:
            with open(STATE_FILE, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def _save(self, data: dict) -> None:
        try:
            with open(STATE_FILE, "w", encoding="utf-8") as fh:
                json.dump(data, fh)
        except OSError:
            pass

    async def check_all(self, http: aiohttp.ClientSession) -> None:
        cams = self.settings.cameras
        results = await asyncio.gather(*(self._check(http, c) for c in cams))
        for cam, res in zip(cams, results):
            self.results[cam.id] = res
            if res["ok"]:
                LOG.info("%s: OK – %s %sx%s", cam.name, res["codec"], res["width"], res["height"])
            else:
                LOG.warning("%s: FEJL – %s", cam.name, res["error"])

    async def _check(self, http: aiohttp.ClientSession, cam) -> dict:
        res = await probe(cam.url)
        if res["ok"] and cam.sub_url:
            res["sub"] = await probe(cam.sub_url)
        return res

    def message(self) -> str:
        lines = []
        for cam in self.settings.cameras:
            r = self.results.get(cam.id) or {}
            ip = host_of(cam.url)
            if r.get("ok"):
                extra = ""
                sub = r.get("sub")
                if sub and not sub.get("ok"):
                    extra = f" – substream virker ikke ({sub.get('error')}), videovæggen bruger hovedstrømmen"
                lines.append(f"✅ **{cam.name}** ({ip}): {r['codec'].upper()} {r['width']}×{r['height']}, optager{extra}")
            else:
                lines.append(f"❌ **{cam.name}** ({ip}): {r.get('error', 'ukendt fejl')}")
        return "\n".join(lines)

    async def notify_if_changed(self, http: aiohttp.ClientSession) -> None:
        sig = {c.id: [c.url.split("@")[-1], bool(self.results.get(c.id, {}).get("ok"))] for c in self.settings.cameras}
        if sig == self._load():
            return
        self._save(sig)
        token = os.environ.get("SUPERVISOR_TOKEN")
        if not token:
            return
        ok = sum(1 for r in self.results.values() if r.get("ok"))
        title = f"NVR: {ok} af {len(self.settings.cameras)} kameraer virker"
        try:
            async with http.post(NOTIFY_URL, headers={"Authorization": f"Bearer {token}"},
                                 json={"title": title, "message": self.message(),
                                       "notification_id": NOTIFICATION_ID},
                                 timeout=aiohttp.ClientTimeout(total=10)) as r:
                if r.status >= 300:
                    LOG.warning("notification failed: HTTP %s", r.status)
        except Exception as exc:  # noqa: BLE001
            LOG.warning("notification failed: %s", exc)

    async def run(self, http: aiohttp.ClientSession) -> None:
        """First check shortly after start, then re-check failing cameras every 2 minutes."""
        missing = [c for c in self.settings.cameras if c.id not in self.results]
        if missing and self.results:
            # hot-applied change: test the new/changed cameras first, quickly
            await asyncio.sleep(3)
            for cam, res in zip(missing, await asyncio.gather(*(self._check(http, c) for c in missing))):
                self.results[cam.id] = res
            await self.notify_if_changed(http)
            await asyncio.sleep(30)
        else:
            await asyncio.sleep(8)
        await self.check_all(http)
        await self.notify_if_changed(http)
        while True:
            await asyncio.sleep(120)
            failing = [c for c in self.settings.cameras if not self.results.get(c.id, {}).get("ok")]
            if not failing:
                continue
            for cam in failing:
                self.results[cam.id] = await self._check(http, cam)
            await self.notify_if_changed(http)
