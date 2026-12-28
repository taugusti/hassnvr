"""Per-camera ffmpeg recorder: copies the stream (no re-encode) into fixed-length MP4 segments.

ffmpeg writes to a local cache; finished segments are moved to the storage share and indexed.
If the share is unavailable, segments wait in the cache (bounded) and are moved later.
"""
from __future__ import annotations

import asyncio
import calendar
import logging
import os
import shutil
import time

from settings import Camera
from store import Store

LOG = logging.getLogger("recorder")
CACHE_DISK = os.environ.get("HASSNVR_CACHE", "/var/cache/hassnvr")   # the container disk, not part of backups
CACHE_RAM = os.environ.get("HASSNVR_CACHE", "/tmp/hassnvr-cache")     # /tmp is memory (tmpfs: true in config.yaml)
CACHE_ROOT = CACHE_DISK
CACHE_LIMIT_BYTES = 4 * 1024**3  # across all cameras
STALL_SECONDS = 45


def configure_cache(in_ram: bool, mem_total: int | None = None) -> None:
    """In memory the cache spares an SD card, but it must stay small: 15 % of the memory, at most 1 GB."""
    global CACHE_ROOT, CACHE_LIMIT_BYTES
    CACHE_ROOT = CACHE_RAM if in_ram else CACHE_DISK
    if in_ram:
        mem = mem_total or os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        CACHE_LIMIT_BYTES = min(1024**3, mem * 15 // 100)
    else:
        CACHE_LIMIT_BYTES = 4 * 1024**3


def segment_start_from_name(name: str) -> float | None:
    """'20261219081500.mp4' (UTC) -> epoch seconds."""
    stem = name.split(".", 1)[0]
    if len(stem) != 14 or not stem.isdigit():
        return None
    try:
        t = time.strptime(stem, "%Y%m%d%H%M%S")
    except ValueError:
        return None
    return float(calendar.timegm(t))


def storage_relpath(camera_id: str, start: float) -> str:
    t = time.gmtime(start)
    return f"{camera_id}/{time.strftime('%Y-%m-%d', t)}/{time.strftime('%H-%M-%S', t)}.mp4"


def build_ffmpeg_cmd(input_url: str, out_dir: str, segment_seconds: int, audio: bool) -> list[str]:
    cmd = [
        "ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "warning",
        "-rtsp_transport", "tcp", "-timeout", "15000000",
        "-fflags", "+genpts+discardcorrupt",
        "-i", input_url,
        "-map", "0:v:0",
    ]
    if audio:
        cmd += ["-map", "0:a:0?", "-c:a", "aac", "-b:a", "64k"]
    cmd += [
        "-c:v", "copy",
        "-f", "segment",
        "-segment_time", str(segment_seconds),
        "-segment_atclocktime", "1",
        "-reset_timestamps", "1",
        "-strftime", "1",
        "-segment_format", "mp4",
        "-segment_format_options", "movflags=+frag_keyframe+empty_moov+default_base_moof",
        os.path.join(out_dir, "%Y%m%d%H%M%S.mp4"),
    ]
    return cmd


async def probe_duration(path: str) -> float | None:
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), 20)
        return float(out.decode().strip())
    except Exception:  # noqa: BLE001 - any failure means unknown duration
        return None


class Recorder:
    def __init__(self, cam: Camera, store: Store, storage: str, segment_seconds: int, input_url: str):
        self.cam = cam
        self.store = store
        self.storage = storage
        self.segment_seconds = segment_seconds
        self.input_url = input_url
        self.cache = os.path.join(CACHE_ROOT, cam.id)
        self.proc: asyncio.subprocess.Process | None = None
        self.state = "starting"
        self.last_error = ""
        self.last_segment_end = 0.0
        self.restarts = 0
        self._fails = 0
        self._last_logged: str | None = None
        self._last_line = ""
        self._stop_reason = ""
        self.last_restart_at: float | None = None
        self.harmless = 0
        self._stop = False

    # ffmpeg lifecycle -----------------------------------------------------
    async def run(self) -> None:
        os.makedirs(self.cache, exist_ok=True)
        asyncio.create_task(self._mover_loop())
        backoff = 2
        while not self._stop:
            cmd = build_ffmpeg_cmd(self.input_url, self.cache, self.segment_seconds, self.cam.audio)
            LOG.info("%s: starting ffmpeg", self.cam.name)
            env = dict(os.environ, TZ="UTC")
            started = time.monotonic()
            self.proc = await asyncio.create_subprocess_exec(
                *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE, env=env)
            self.state = "recording"
            stderr_task = asyncio.create_task(self._read_stderr(self.proc))
            watchdog = asyncio.create_task(self._watchdog(self.proc))
            self._stop_reason = ""
            rc = await self.proc.wait()
            watchdog.cancel()
            await stderr_task
            if self._stop:
                break
            self.restarts += 1
            self.state = "error"
            # why it stopped: the watchdog's reason, else ffmpeg's last real (non-harmless) message
            self.last_error = self._stop_reason or self._last_line or f"ffmpeg stoppede (kode {rc})"
            self.last_restart_at = time.time()
            ran = time.monotonic() - started
            if ran > 120:
                backoff, self._fails = 2, 0
            else:
                self._fails += 1
                backoff = min(backoff * 2, 300)
            msg = self.last_error or "-"
            # warn once per kind of error; repeats of the same error only at debug level
            if self._fails <= 1 or msg != self._last_logged:
                LOG.warning("%s: recording stopped (%s) – retrying in %ss", self.cam.name, msg, backoff)
                self._last_logged = msg
            else:
                LOG.debug("%s: still failing (%s) – retrying in %ss", self.cam.name, msg, backoff)
            await asyncio.sleep(backoff)

    async def stop(self) -> None:
        self._stop = True
        if self.proc and self.proc.returncode is None:
            self.proc.terminate()
            try:
                await asyncio.wait_for(self.proc.wait(), 10)
            except asyncio.TimeoutError:
                self.proc.kill()
        await self.flush()

    # ffmpeg warnings that are normal with these cameras and change nothing in the recording:
    # a timestamp one tick out of order (ffmpeg corrects it) and an RTSP keep-alive answer it didn't expect
    HARMLESS = ("Non-monotonic DTS", "bad cseq", "changing to", "This may result in incorrect timestamps")

    async def _read_stderr(self, proc) -> None:
        assert proc.stderr
        self._last_line = ""
        async for line in proc.stderr:
            text = line.decode(errors="replace").strip()
            if not text:
                continue
            LOG.debug("%s ffmpeg: %s", self.cam.name, text)
            if any(h in text for h in self.HARMLESS):
                self.harmless += 1
                continue
            self._last_line = text[-300:]

    async def _watchdog(self, proc) -> None:
        """Kill ffmpeg if the newest cache file stops growing."""
        await asyncio.sleep(STALL_SECONDS)
        last = None
        while proc.returncode is None:
            files = self._cache_files()
            sig = None
            if files:
                p = os.path.join(self.cache, files[-1])
                try:
                    sig = (files[-1], os.path.getsize(p))
                except OSError:
                    sig = None
            if sig is not None and sig == last:
                self._stop_reason = "kameraet holdt op med at sende video (genstartet automatisk)"
                LOG.warning("%s: no data for %ss – restarting ffmpeg", self.cam.name, STALL_SECONDS)
                proc.kill()
                return
            if sig is None and last is None and files == []:
                self._stop_reason = "ingen optagelse skrevet (genstartet automatisk)"
                LOG.warning("%s: no segment after %ss – restarting ffmpeg", self.cam.name, STALL_SECONDS)
                proc.kill()
                return
            last = sig
            await asyncio.sleep(STALL_SECONDS)

    # segment handling -----------------------------------------------------
    def _cache_files(self) -> list[str]:
        try:
            return sorted(f for f in os.listdir(self.cache) if f.endswith(".mp4"))
        except FileNotFoundError:
            return []

    async def _mover_loop(self) -> None:
        while not self._stop:
            try:
                files = self._cache_files()
                running = self.proc is not None and self.proc.returncode is None
                done = files[:-1] if running else files
                for name in done:
                    await self._finalize(name)
            except Exception as exc:  # noqa: BLE001
                LOG.exception("%s: mover error: %s", self.cam.name, exc)
            await asyncio.sleep(3)

    async def flush(self) -> None:
        for name in self._cache_files():
            await self._finalize(name)

    async def _finalize(self, name: str) -> None:
        src = os.path.join(self.cache, name)
        start = segment_start_from_name(name)
        try:
            size = os.path.getsize(src)
        except OSError:
            return
        if start is None or size < 1024:
            LOG.debug("%s: dropping invalid segment %s (%d bytes)", self.cam.name, name, size)
            _unlink(src)
            return
        duration = await probe_duration(src)
        if not duration or duration <= 0:
            duration = float(self.segment_seconds)
        rel = storage_relpath(self.cam.id, start)
        dst = os.path.join(self.storage, rel)
        try:
            await asyncio.to_thread(_move, src, dst)
        except OSError as exc:
            self.last_error = f"storage: {exc}"
            LOG.warning("%s: cannot move segment to storage (%s) – keeping in cache", self.cam.name, exc)
            return
        self.store.add_segment(self.cam.id, start, start + duration, rel, size)
        self.last_segment_end = start + duration

    def status(self) -> dict:
        return {
            "state": self.state,
            "last_error": self.last_error if self.state != "recording" else "",
            "last_restart_at": self.last_restart_at,
            "last_restart_reason": self.last_error,
            "harmless_warnings": self.harmless,
            "last_segment_end": self.last_segment_end,
            "restarts": self.restarts,
            "cached_segments": len(self._cache_files()),
        }


def _move(src: str, dst: str) -> None:
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".part"
    shutil.copyfile(src, tmp)
    os.replace(tmp, dst)
    os.unlink(src)


def _unlink(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def enforce_cache_limit() -> None:
    """Drop the oldest cached segments if the share has been unreachable for long."""
    entries = []
    for root, _dirs, files in os.walk(CACHE_ROOT):
        for f in files:
            p = os.path.join(root, f)
            try:
                st = os.stat(p)
            except OSError:
                continue
            entries.append((st.st_mtime, st.st_size, p))
    total = sum(e[1] for e in entries)
    if total <= CACHE_LIMIT_BYTES:
        return
    for _mtime, size, p in sorted(entries):
        _unlink(p)
        total -= size
        LOG.warning("cache over limit – dropped %s", p)
        if total <= CACHE_LIMIT_BYTES * 0.9:
            break
