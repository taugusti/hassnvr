"""HTTP service for hassnvr:  POST /detect?camera=<id>&first=0|1[&zones=22x18:<cells>]  (body: a JPEG)  -> JSON.

The model sees 640 × 640 pixels, so a small figure disappears in a whole picture. From an event's second picture on, the
part of the picture where something moved since the previous one is cut out and looked at instead.
"""
from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import cv2
import numpy as np

from detector import Detector, draw

HERE = os.path.dirname(os.path.abspath(__file__))
WIDTH = 1280                # wider pictures are reduced to this
SMALL = 320                 # width used to find what moved
KEEP = 60                   # seconds a previous picture is worth comparing with
GROUPS = {"person", "animal", "small_animal"}
MAX_RSS_MB, MIN_FREE_MB = 800, 300


def rss_mb() -> int:
    return int(open("/proc/self/statm").read().split()[1]) * os.sysconf("SC_PAGE_SIZE") // 2 ** 20


def free_mb() -> int:
    return int(re.search(r"MemAvailable:\s+(\d+)", open("/proc/meminfo").read()).group(1)) // 1024


def parse_zones(text: str) -> np.ndarray | None:
    """'22x18:1100…' -> a rows × cols array, 1 = watched, 0 = blind."""
    m = re.fullmatch(r"(\d{1,3})x(\d{1,3}):([01]+)", text or "")
    if not m or len(m[3]) != int(m[1]) * int(m[2]):
        return None
    return np.array(list(m[3]), np.uint8).reshape(int(m[2]), int(m[1]))


def gray(img: np.ndarray) -> np.ndarray:
    h = round(img.shape[0] * SMALL / img.shape[1])
    return cv2.GaussianBlur(cv2.cvtColor(cv2.resize(img, (SMALL, h), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY), (5, 5), 0)


def moved(before: np.ndarray | None, now: np.ndarray, zones: np.ndarray | None) -> tuple[float, float, float, float] | None:
    """The largest thing that changed, as fractions (x1, y1, x2, y2) of the picture."""
    if before is None or before.shape != now.shape:
        return None
    a = now.astype(np.int16) - before
    d = np.abs(a - int(np.median(a))).astype(np.uint8)              # a change of light everywhere is not movement
    m = (d > max(12, 4 * float(d.mean()))).astype(np.uint8)
    if zones is not None:
        m &= cv2.resize(zones, (m.shape[1], m.shape[0]), interpolation=cv2.INTER_NEAREST)
    m = cv2.dilate(m, np.ones((7, 7), np.uint8))
    n, _, st, _ = cv2.connectedComponentsWithStats(m)
    if n < 2:
        return None
    x, y, w, h, area = st[1 + st[1:, 4].argmax()]
    H, W = m.shape
    return (x / W, y / H, (x + w) / W, (y + h) / H) if area >= 80 else None


def window(box: tuple, W: int, H: int) -> tuple[int, int, int, int] | None:
    """Half the picture's width and height around the box; None when it needs the whole picture."""
    cw, ch = W // 2, H // 2
    if (box[2] - box[0]) * W > cw or (box[3] - box[1]) * H > ch:
        return None
    x = int(min(max(0, (box[0] + box[2]) / 2 * W - cw / 2), W - cw))
    y = int(min(max(0, (box[1] + box[3]) / 2 * H - ch / 2), H - ch))
    return x, y, x + cw, y + ch


class Service:
    def __init__(self, detector, min_score: float):
        self.det, self.min_score = detector, min_score
        self.prev: dict[str, tuple[float, np.ndarray]] = {}
        self.lock = threading.Lock()

    def detect(self, jpeg: bytes, camera: str, first: bool, zones: str) -> dict:
        img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("billedet kan ikke læses")
        t0, w0 = time.perf_counter(), img.shape[1]
        if w0 > WIDTH:
            img = cv2.resize(img, (WIDTH, round(img.shape[0] * WIDTH / w0)), interpolation=cv2.INTER_AREA)
        H, W = img.shape[:2]
        with self.lock:
            g = gray(img)
            at, before = self.prev.get(camera, (0, None))
            self.prev[camera] = (time.time(), g)
            box = moved(before, g, parse_zones(zones)) if not first and time.time() - at < KEEP else None
            win = window(box, W, H) if box else None
            x, y, x2, y2 = win or (0, 0, W, H)
            alive = [d for d in self.det.detect(img[y:y2, x:x2], .1) if d.group in GROUPS]
        for d in alive:
            d.box = (d.box[0] + x, d.box[1] + y, d.box[2] + x, d.box[3] + y)
        hits = [d for d in alive if d.score >= self.min_score]
        res = {"dets": [d.as_dict() for d in hits], "best": round(max((d.score for d in alive), default=0), 3), "w": w0,
               "window": win, "ms": round((time.perf_counter() - t0) * 1000)}
        if hits:
            ok, buf = cv2.imencode(".jpg", draw(img, hits), [cv2.IMWRITE_JPEG_QUALITY, 80])
            res["image"] = base64.b64encode(buf.tobytes()).decode() if ok else None
        return res


def handler(service: Service):
    class H(BaseHTTPRequestHandler):
        def reply(self, status: int, body: bytes, typ: str = "application/json") -> None:
            self.send_response(status)
            self.send_header("Content-Type", typ)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            self.reply(200, json.dumps({"ok": True, "ram_mb": rss_mb(), "free_mb": free_mb()}).encode())

        def do_POST(self):  # noqa: N802
            u = urlsplit(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            size = int(self.headers.get("Content-Length") or 0)
            if u.path != "/detect" or not 0 < size < 20_000_000:
                return self.reply(400, b"forkert kald", "text/plain; charset=utf-8")
            body = self.rfile.read(size)
            if free_mb() < MIN_FREE_MB:
                return self.reply(503, "for lidt ledig hukommelse".encode(), "text/plain; charset=utf-8")
            try:
                res = service.detect(body, q.get("camera", ""), q.get("first") == "1", q.get("zones", ""))
            except Exception as exc:  # noqa: BLE001
                return self.reply(500, str(exc).encode(), "text/plain; charset=utf-8")
            self.reply(200, json.dumps(res).encode())
            if rss_mb() > MAX_RSS_MB:
                print("too much memory used – stopping (the watchdog starts it again)", flush=True)
                os._exit(3)

        def log_message(self, *a):
            pass

    return H


def main() -> None:
    try:
        opts = json.load(open("/data/options.json"))
    except OSError:
        opts = {}
    try:
        open("/proc/self/oom_score_adj", "w").write("1000")        # if memory runs out anyway: this goes first
    except OSError:
        pass
    threads = int(opts.get("threads", 2))
    det = Detector(os.path.join(HERE, "model"), "CPU", 640, "LATENCY", 1, threads)
    port = int(os.environ.get("PORT", "8097"))
    print(f"hassnvr detektor: {det.model_name}, {threads} threads, port {port}, {rss_mb()} MB", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), handler(Service(det, float(opts.get("min_score", .4))))).serve_forever()


if __name__ == "__main__":
    main()
