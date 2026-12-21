"""Key frames of a recording, so the browser can fetch it in small pieces.

Over Nabu Casa a long, fast download (a whole 4K minute is ~30 MB) is cut off after ~10 MB. A piece from
one key frame to a later one (a few seconds, a few MB) is copied without re-encoding, and if one piece
fails only that piece is fetched again.
"""
from __future__ import annotations

import asyncio
import json

def parse_packets(lines: list[str]) -> tuple[list[float], list[int], float]:
    """lines: 'pts_time,flags' per video packet in file order.
    Returns the key frame times, the number of packets from each key frame up to the next one,
    and the end time of the last packet."""
    keys: list[float] = []
    counts: list[int] = []
    end = 0.0
    for ln in lines:
        p = ln.strip().split(",")
        try:
            t = float(p[0])
        except (ValueError, IndexError):
            continue
        end = max(end, t)
        if len(p) > 1 and "K" in p[1]:
            keys.append(t)
            counts.append(1)
        elif counts:
            counts[-1] += 1
    return keys, counts, end


def clip_cmd(path: str, ss: float, n: int = 0) -> list[str]:
    """ffmpeg command for a piece from the key frame at ss (exact, as ffprobe gave it) of n video packets
    (0 = to the end), copied as fragmented MP4 to stdout."""
    limit = ["-frames:v", str(n)] if n > 0 else []
    return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-ss", f"{ss:.6f}", "-i", path,
            "-an", "-c:v", "copy", *limit, "-movflags", "frag_keyframe+empty_moov+default_base_moof",
            "-f", "mp4", "pipe:1"]


def mime(stream: dict) -> str:
    """MSE type for the stream as ffprobe describes it (codec_name, profile, level, codec_tag_string)."""
    codec = stream.get("codec_name")
    level = int(stream.get("level") or 0)
    profile = str(stream.get("profile") or "")
    if codec == "hevc":
        tag = stream.get("codec_tag_string") if stream.get("codec_tag_string") in ("hvc1", "hev1") else "hvc1"
        prof = "2.4" if "10" in profile else "1.6"
        return f'video/mp4; codecs="{tag}.{prof}.L{level or 153}.B0"'
    if codec == "h264":
        idc = {"Baseline": 0x42, "Constrained Baseline": 0x42, "Main": 0x4D, "Extended": 0x58,
               "High": 0x64}.get(profile, 0x64)
        cons = 0xE0 if profile == "Constrained Baseline" else 0x00
        return f'video/mp4; codecs="avc1.{idc:02X}{cons:02X}{(level or 40):02X}"'
    return ""


async def probe(path: str) -> dict:
    """Key frames, packets per key frame interval, end time and MSE type of one recording."""
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "packet=pts_time,flags", "-of", "csv=p=0", path,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    out, _ = await asyncio.wait_for(proc.communicate(), 30)
    keys, counts, end = parse_packets(out.decode(errors="replace").splitlines())
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=codec_name,profile,level,codec_tag_string", "-of", "json", path,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    out, _ = await asyncio.wait_for(proc.communicate(), 15)
    try:
        streams = json.loads(out or b"{}").get("streams") or [{}]
    except ValueError:
        streams = [{}]
    return {"keys": keys, "counts": counts, "end": end, "mime": mime(streams[0])}
