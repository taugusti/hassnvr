"""Runs go2rtc: one connection per camera, shared by the recorder (RTSP restream) and live view (MSE)."""
from __future__ import annotations

import asyncio
import json
import logging

from settings import Settings

LOG = logging.getLogger("go2rtc")
API = "http://127.0.0.1:1984"
RTSP = "rtsp://127.0.0.1:8554"
CONFIG = "/tmp/go2rtc.yaml"


def build_config(settings: Settings) -> dict:
    streams: dict[str, list[str]] = {}
    for cam in settings.cameras:
        streams[cam.id] = [cam.url]
        if cam.sub_url:
            streams[f"{cam.id}_sub"] = [cam.sub_url]
    return {
        "api": {"listen": "127.0.0.1:1984", "origin": "*"},
        "rtsp": {"listen": "127.0.0.1:8554"},
        "webrtc": {"listen": ""},
        "srtp": {"listen": ""},
        "log": {"level": "warn"},
        "streams": streams,
    }


def write_config(settings: Settings) -> None:
    # YAML is a superset of JSON
    with open(CONFIG, "w", encoding="utf-8") as fh:
        json.dump(build_config(settings), fh, indent=1)


async def run(settings: Settings) -> None:
    write_config(settings)
    while True:
        LOG.info("starting go2rtc")
        try:
            proc = await asyncio.create_subprocess_exec(
                "go2rtc", "-config", CONFIG,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        except OSError as exc:
            LOG.error("cannot start go2rtc: %s", exc)
            await asyncio.sleep(30)
            continue
        assert proc.stdout
        async for line in proc.stdout:
            text = line.decode(errors="replace").rstrip()
            if text:
                LOG.info("%s", text)
        rc = await proc.wait()
        LOG.warning("go2rtc exited rc=%s – restarting in 5s", rc)
        await asyncio.sleep(5)
