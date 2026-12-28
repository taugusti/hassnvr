#!/usr/bin/env python3
"""Test shim for ffmpeg/ffprobe: RTSP inputs (the cameras and go2rtc's restream) are replaced by the
acceptance test's sample videos. Everything else goes to the real program unchanged.

Mapping (JSON file in $HASSNVR_TEST_MAP): {"stream": {"<go2rtc stream>": "<file>"}, "host": {"<ip>": "<file>"},
"dead_hosts": ["<ip>", ...], "dead_paths": ["/path", ...]} – a camera whose host (or stream path) is "dead"
behaves as unreachable."""
import json
import os
import sys
from urllib.parse import urlsplit

REAL = {"ffmpeg": "/usr/bin/ffmpeg", "ffprobe": "/usr/bin/ffprobe"}
RTSP_ONLY = {"-rtsp_transport": 1, "-timeout": 1, "-rw_timeout": 1, "-stimeout": 1}


def sample_for(url: str, m: dict):
    u = urlsplit(url)
    if u.hostname in m.get("dead_hosts", []) or u.path in m.get("dead_paths", []):
        return "DEAD"
    if u.hostname == "127.0.0.1" and u.port == 8554:
        name = u.path.strip("/")
        return m["stream"].get(name) or m["stream"].get(name.replace("_h264", "").replace("_sub", ""))
    return m["host"].get(u.hostname)


def main() -> None:
    prog = os.path.basename(sys.argv[0])
    args = sys.argv[1:]
    m = json.load(open(os.environ["HASSNVR_TEST_MAP"]))
    out, i, rtsp = [], 0, False
    while i < len(args):
        a = args[i]
        if a in RTSP_ONLY and any(x.startswith("rtsp://") for x in args):
            i += 1 + RTSP_ONLY[a]
            continue
        if a == "-i" and i + 1 < len(args) and args[i + 1].startswith("rtsp://"):
            f = sample_for(args[i + 1], m)
            if f in (None, "DEAD"):
                sys.stderr.write(f"Connection to tcp://{urlsplit(args[i+1]).hostname}:554 failed: No route to host\n")
                sys.exit(1)
            if prog == "ffmpeg":
                out += ["-re", "-stream_loop", "-1"]
            out += ["-i", f]
            rtsp = True
            i += 2
            continue
        if prog == "ffprobe" and a.startswith("rtsp://"):
            f = sample_for(a, m)
            if f in (None, "DEAD"):
                sys.stderr.write("Connection refused\n")
                sys.exit(1)
            out.append(f)
            i += 1
            continue
        out.append(a)
        i += 1
    if rtsp and prog == "ffmpeg":                      # live-only input flags make no sense for a file
        j = 0
        while j < len(out) - 1:
            if out[j] == "-fflags" and out[j + 1] == "nobuffer":
                del out[j:j + 2]
                continue
            j += 1
    os.execv(REAL[prog], [REAL[prog]] + out)


main()
