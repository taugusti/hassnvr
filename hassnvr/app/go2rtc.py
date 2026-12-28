"""Runs go2rtc: one connection per camera, shared by the recorder (RTSP restream) and live view (MSE)."""
from __future__ import annotations

import asyncio
import json
import os
import re
import logging

from settings import Settings

LOG = logging.getLogger("go2rtc")
API = "http://127.0.0.1:1984"
RTSP = "rtsp://127.0.0.1:8554"
CONFIG = os.environ.get("HASSNVR_GO2RTC_CONFIG", "/tmp/go2rtc.yaml")


def build_config(settings: Settings) -> dict:
    streams: dict[str, list[str]] = {}
    for cam in settings.cameras:
        streams[cam.id] = [cam.url]
        if cam.sub_url:
            streams[f"{cam.id}_sub"] = [cam.sub_url]
        # H.264 version for browsers without H.265 – go2rtc only runs it while somebody watches
        streams[f"{cam.id}_h264"] = [h264_source(cam.id)]
    return {
        "api": {"listen": "127.0.0.1:1984", "origin": "*"},
        "rtsp": {"listen": "127.0.0.1:8554"},
        "webrtc": {"listen": ""},
        "srtp": {"listen": ""},
        "log": {"level": "warn"},
        "streams": streams,
    }


def h264_source(stream: str) -> str:
    return f"ffmpeg:{stream}#video=h264#width=1280"


def to_yaml(cfg: dict) -> str:
    """Block-style YAML (go2rtc edits this file itself when streams are added/removed via its API)."""
    lines = []
    for section, values in cfg.items():
        lines.append(f"{section}:")
        for k, v in values.items():
            items = v if isinstance(v, list) else None
            if items is not None:
                lines.append(f"  {json.dumps(k)}:")
                lines += [f"    - {json.dumps(x)}" for x in items]
            else:
                lines.append(f"  {k}: {json.dumps(v)}")
    return "\n".join(lines) + "\n"


def write_config(settings: Settings) -> None:
    with open(CONFIG, "w", encoding="utf-8") as fh:
        fh.write(to_yaml(build_config(settings)))


_PROC: asyncio.subprocess.Process | None = None


def restart() -> None:
    """Kill go2rtc; run() restarts it with the current config."""
    if _PROC and _PROC.returncode is None:
        _PROC.terminate()


async def run(get_settings) -> None:
    global _PROC
    while True:
        write_config(get_settings())
        LOG.info("starting go2rtc")
        try:
            proc = await asyncio.create_subprocess_exec(
                "go2rtc", "-config", CONFIG,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        except OSError as exc:
            LOG.error("cannot start go2rtc: %s", exc)
            await asyncio.sleep(30)
            continue
        _PROC = proc
        assert proc.stdout
        async for line in proc.stdout:
            text = line.decode(errors="replace").rstrip()
            if text:
                LOG.info("%s", text)
        rc = await proc.wait()
        LOG.warning("go2rtc exited rc=%s – restarting", rc)
        await asyncio.sleep(1)


async def update_streams(http, add: dict[str, str], remove: list[str]) -> bool:
    """Change streams in the running go2rtc without restarting it (other cameras keep recording)."""
    import aiohttp
    ok = True
    try:
        for name in remove:
            async with http.delete(f"{API}/api/streams", params={"src": name},
                                   timeout=aiohttp.ClientTimeout(total=5)) as r:
                if r.status >= 400 and r.status != 404:
                    LOG.warning("go2rtc: could not remove stream %s: HTTP %s %s", name, r.status, (await r.text())[:200])
                    ok = False
        for name, src in add.items():
            async with http.put(f"{API}/api/streams", params={"name": name, "src": src},
                                timeout=aiohttp.ClientTimeout(total=5)) as r:
                if r.status >= 400:
                    LOG.warning("go2rtc: could not add stream %s: HTTP %s %s", name, r.status,
                                re.sub(r"//[^@/]+@", "//***@", (await r.text())[:200]))
                    ok = False
    except Exception as exc:  # noqa: BLE001
        LOG.warning("go2rtc API: %s", exc)
        ok = False
    return ok
