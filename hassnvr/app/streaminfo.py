"""Measures what each camera actually sends: frame rate, key-frame interval and bitrate.

Measured through the local go2rtc restream (no extra connection to the camera) by reading the video
packets for a few seconds. Runs shortly after start, every 6 hours, and on request from the UI.
"""
from __future__ import annotations

import asyncio
import logging
import time

import go2rtc

LOG = logging.getLogger("streaminfo")
SECONDS = 12          # long enough to see at least two key frames at a 5 s interval
EVERY = 6 * 3600


def analyse(lines: list[str]) -> dict:
    """lines: 'pts_time,size,flags' per video packet."""
    pkts = []
    for ln in lines:
        parts = ln.strip().split(",")
        if len(parts) < 3:
            continue
        try:
            pkts.append((float(parts[0]), int(parts[1]), "K" in parts[2]))
        except ValueError:
            continue
    if len(pkts) < 3:
        return {"ok": False, "error": "ingen video modtaget"}
    pkts.sort()
    span = pkts[-1][0] - pkts[0][0]
    if span <= 0:
        return {"ok": False, "error": "ugyldige tidsstempler"}
    fps = (len(pkts) - 1) / span
    keys = [p[0] for p in pkts if p[2]]
    gaps = [b - a for a, b in zip(keys, keys[1:])]
    gop = round(sum(gaps) / len(gaps), 2) if gaps else None
    kbps = round(sum(p[1] for p in pkts) * 8 / span / 1000)
    return {"ok": True, "fps": round(fps, 1), "gop": gop, "gop_min": round(span, 1) if gop is None else None,
            "kbps": kbps, "at": time.time()}


async def measure(stream: str) -> dict:
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffprobe", "-v", "error", "-rtsp_transport", "tcp", "-timeout", "10000000",
            "-select_streams", "v:0", "-show_entries", "packet=pts_time,size,flags",
            "-of", "csv=p=0", "-read_intervals", f"%+{SECONDS}", f"{go2rtc.RTSP}/{stream}",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(proc.communicate(), SECONDS + 25)
    except asyncio.TimeoutError:
        return {"ok": False, "error": "timeout"}
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    res = analyse(out.decode(errors="replace").splitlines())
    if not res["ok"] and err:
        res["error"] = err.decode(errors="replace").strip().splitlines()[-1][:160]
    return res


def advice(main: dict | None, cam_id: str = "") -> list[str]:
    tips = []
    if not main or not main.get("ok"):
        return tips
    want = 15 if cam_id == "indkorsel" else 10
    if main["fps"] < want - 1.5:
        tips.append(f"billedrate {main['fps']} fps – anbefalet {want}")
    gop = main.get("gop")
    if gop is None:
        tips.append(f"under ét nøglebillede på {main.get('gop_min')} s – sæt I-frame-interval til 1–2 s og slå smart codec fra")
    elif gop > 2.5:
        tips.append(f"nøglebillede hvert {gop} s – sæt til 1–2 s (og slå smart codec fra)")
    return tips


class StreamInfo:
    def __init__(self):
        self.results: dict[str, dict] = {}      # stream name -> result
        self.running = False
        self._kick = asyncio.Event()

    def request(self) -> None:
        self._kick.set()

    async def measure_all(self, streams: list[str]) -> None:
        self.running = True
        sem = asyncio.Semaphore(3)

        async def one(s: str) -> None:
            async with sem:
                self.results[s] = await measure(s)

        try:
            await asyncio.gather(*(one(s) for s in streams))
            for s in streams:
                LOG.info("%s: %s", s, self.results.get(s))
        finally:
            self.running = False

    async def run(self, get_streams) -> None:
        await asyncio.sleep(60)          # let go2rtc and the recorders settle first
        while True:
            try:
                await self.measure_all(get_streams())
            except Exception as exc:  # noqa: BLE001
                LOG.warning("stream measurement failed: %s", exc)
            self._kick.clear()
            try:
                await asyncio.wait_for(self._kick.wait(), EVERY)
            except asyncio.TimeoutError:
                pass
