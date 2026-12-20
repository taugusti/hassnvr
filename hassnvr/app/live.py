"""Live pictures for the video wall.

While somebody is watching a camera, one ffmpeg reads its substream from go2rtc (one steady connection)
and produces up to FPS JPEG pictures per second. They are handed out as an MJPEG stream (works in every browser
and in the HA app) and as "latest picture". When nobody has asked for a picture for IDLE seconds, ffmpeg
is stopped again.
"""
from __future__ import annotations

import asyncio
import logging
import time

import go2rtc

LOG = logging.getLogger("live")
IDLE = 20          # stop a camera's picture producer this long after the last viewer
FPS = 10           # most a client gets; each client asks for its own rate and is flow-controlled
WIDTH = 640


class Producer:
    def __init__(self, stream: str):
        self.stream = stream
        self.latest: bytes | None = None
        self.latest_at = 0.0
        self.last_wanted = time.time()
        self.cond = asyncio.Condition()
        self.task: asyncio.Task | None = None
        self.error = ""

    def want(self) -> None:
        self.last_wanted = time.time()
        if not self.task or self.task.done():
            self.task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        backoff = 1
        while time.time() - self.last_wanted < IDLE:
            proc = await asyncio.create_subprocess_exec(
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
                "-rtsp_transport", "tcp", "-timeout", "10000000", "-fflags", "nobuffer",
                "-i", f"{go2rtc.RTSP}/{self.stream}",
                "-an", "-vf", f"fps={FPS},scale={WIDTH}:-2", "-q:v", "7",
                "-f", "image2pipe", "-c:v", "mjpeg", "pipe:1",
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            buf = b""
            try:
                while time.time() - self.last_wanted < IDLE:
                    try:
                        chunk = await asyncio.wait_for(proc.stdout.read(65536), 15)
                    except asyncio.TimeoutError:
                        self.error = "ingen billeder fra kameraet"
                        break
                    if not chunk:
                        break
                    buf += chunk
                    # split complete JPEGs (FFD8 … FFD9)
                    while True:
                        s = buf.find(b"\xff\xd8")
                        e = buf.find(b"\xff\xd9", s + 2) if s >= 0 else -1
                        if s < 0 or e < 0:
                            if s > 0:
                                buf = buf[s:]
                            break
                        frame, buf = buf[s:e + 2], buf[e + 2:]
                        async with self.cond:
                            self.latest, self.latest_at, self.error = frame, time.time(), ""
                            self.cond.notify_all()
                        backoff = 1
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            if time.time() - self.last_wanted >= IDLE:
                break
            err = (await proc.stderr.read()).decode(errors="replace").strip() if proc.stderr else ""
            if err:
                self.error = err.splitlines()[-1][:200]
            LOG.debug("live %s: producer stopped (%s) – retry in %ss", self.stream, self.error, backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 20)
        LOG.debug("live %s: idle, stopped", self.stream)

    async def next_frame(self, after: float, timeout: float = 10) -> tuple[bytes | None, float]:
        async with self.cond:
            if self.latest_at <= after:
                try:
                    await asyncio.wait_for(self.cond.wait_for(lambda: self.latest_at > after), timeout)
                except asyncio.TimeoutError:
                    return None, after
            return self.latest, self.latest_at


class Live:
    def __init__(self):
        self.producers: dict[str, Producer] = {}

    def get(self, stream: str) -> Producer:
        p = self.producers.get(stream)
        if not p:
            p = self.producers[stream] = Producer(stream)
        p.want()
        return p

    def status(self) -> dict:
        now = time.time()
        return {k: {"running": bool(p.task and not p.task.done()), "age": round(now - p.latest_at, 1) if p.latest_at else None,
                    "error": p.error} for k, p in self.producers.items()}
