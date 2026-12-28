"""Measures YOLO11n on this machine with real recordings and pasted-in people and animals. Reads /media only; the
pictures stay on this machine (result page on the ingress port). Temporary – not part of hassnvr."""
import glob
import json
import os
import random
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np

from detector import Detector

HERE = os.path.dirname(os.path.abspath(__file__))
NVR = os.environ.get("NVR", "/media/nvr")
DAY = os.environ.get("DAY", "2026-12-28")
# recordings are filed under UTC; x = the part of the picture that is not a blind zone
CAMS = {"gaardhave": (0, 1), "nord": (0, 1), "forhave": (0, .42), "terrasse": (.38, 1)}
LIGHT = {"dag": ("13-20", "14-20"), "nat": ("16-30", "20-00")}
SIZES = (.06, .10, .16, .25, .40)            # height of the figure as part of the picture's height
CONF = (.25, .4, .5, .6)
WANT = {"person": {"person"}, "dyr": {"animal", "small_animal"}}
R = {"status": "starter"}
SHEETS: dict[str, bytes] = {}


def temp():
    try:
        return round(int(open("/sys/class/thermal/thermal_zone0/temp").read()) / 1000, 1)
    except OSError:
        return None


def rss_mb():
    return int(open("/proc/self/statm").read().split()[1]) * os.sysconf("SC_PAGE_SIZE") // 2 ** 20


def free_mb():
    return int(re.search(r"MemAvailable:\s+(\d+)", open("/proc/meminfo").read()).group(1)) // 1024


def guard():
    """Never at the expense of Home Assistant: stop at 800 MB, or when the machine has less than 500 MB left."""
    while True:
        R["ram_mb"], R["ram_max_mb"], R["ledig_ram_mb"] = rss_mb(), max(rss_mb(), R.get("ram_max_mb", 0)), free_mb()
        if rss_mb() > 800 or free_mb() < 500:
            print("stopper selv:", R["ram_mb"], "MB brugt,", R["ledig_ram_mb"], "MB ledig", flush=True)
            os._exit(3)
        time.sleep(.5)


def small(img, box):
    """Pictures for the sheet are kept small."""
    s = 320 / img.shape[1]
    return cv2.resize(img, (320, round(img.shape[0] * s))), tuple(v * s for v in box)


def backgrounds(cam, light, n):
    lo, hi = LIGHT[light]
    files = [f for f in sorted(glob.glob(f"{NVR}/{cam}/{DAY}/*.mp4")) if lo <= os.path.basename(f)[:5] <= hi]
    out = []
    for k in range(n):
        if not files:
            break
        cap = cv2.VideoCapture(files[int(k * len(files) / n)])
        ok, img = cap.read()
        cap.release()
        if ok:                                               # 1280 wide is plenty: the model looks at 640
            out.append(cv2.resize(img, (1280, round(img.shape[0] * 1280 / img.shape[1])), interpolation=cv2.INTER_AREA))
        del img
    return out


SPRITES = {os.path.basename(f)[:-4]: cv2.imread(f, cv2.IMREAD_UNCHANGED) for f in sorted(glob.glob(HERE + "/sprites/*.png"))}


def paste(bg, name, size, light, xr, rnd):
    """The figure in the scene's light; returns the picture and the figure's box."""
    H, W = bg.shape[:2]
    s = SPRITES[name]
    h = max(8, int(H * size))
    w = max(4, int(s.shape[1] * h / s.shape[0]))
    s = cv2.resize(s, (w, h), interpolation=cv2.INTER_AREA)
    if rnd.random() < .5:
        s = s[:, ::-1]
    x = int(rnd.uniform(xr[0] * W, max(xr[0] * W + 1, xr[1] * W - w)))
    foot = rnd.uniform(max(.45, size + .02), .97) * H        # on the ground, not in the sky
    x, y = min(max(0, x), W - w), max(0, int(foot) - h)
    out = bg.copy()
    roi = out[y:y + h, x:x + w].astype(np.float32)
    fig, a = s[:, :, :3].astype(np.float32), s[:, :, 3:].astype(np.float32) / 255
    lum = float(roi.mean())
    if light == "nat":                                       # lit by the camera's infrared lamp: grey, a bit above the ground
        g = cv2.cvtColor(fig.astype(np.uint8), cv2.COLOR_BGR2GRAY).astype(np.float32)
        g = (g - g.mean()) * .45 + min(200, lum * 1.35 + 14)
        fig = np.repeat(g[:, :, None], 3, 2)
    else:
        fig = fig * np.clip((lum + 50) / (fig.mean() + 50), .55, 1.25)
    k = max(1, int(h * .02)) | 1                             # walking pace at the camera's shutter time
    if light == "nat" and k > 1:
        fig, a = cv2.blur(fig, (k, 1)), cv2.blur(a, (k, 1))
        a = a[:, :, None] if a.ndim == 2 else a
    fig = cv2.GaussianBlur(fig, (0, 0), .8) + np.random.default_rng(rnd.randrange(1 << 30)).normal(0, 3, fig.shape)
    out[y:y + h, x:x + w] = np.clip(roi * (1 - a) + fig * a, 0, 255).astype(np.uint8)
    # through a JPEG, so the edges look like the rest of the video
    out = cv2.imdecode(cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, 80])[1], 1)
    return out, (x, y, x + w, y + h)


def best(dets, box, kind):
    """Highest score of a right-kind detection on the figure (centre inside it)."""
    sc = 0.0
    for d in dets:
        cx, cy = (d.box[0] + d.box[2]) / 2, (d.box[1] + d.box[3]) / 2
        if d.group in WANT[kind] and box[0] <= cx <= box[2] and box[1] <= cy <= box[3]:
            sc = max(sc, d.score)
    return sc


def crop(img, box, rnd):
    """A cut-out of half the picture's width around the place that moved."""
    H, W = img.shape[:2]
    cw, ch = W // 2, H // 2
    cx = (box[0] + box[2]) / 2 + rnd.uniform(-.1, .1) * cw
    cy = (box[1] + box[3]) / 2 + rnd.uniform(-.1, .1) * ch
    x, y = int(min(max(0, cx - cw / 2), W - cw)), int(min(max(0, cy - ch / 2), H - ch))
    return img[y:y + ch, x:x + cw], (box[0] - x, box[1] - y, box[2] - x, box[3] - y)


def sheet(items, cols=5):
    tiles = []
    for img, box, text in items:
        s = 320 / img.shape[1]
        t = cv2.resize(img, (320, 200))
        if box is not None:
            sy = 200 / img.shape[0]
            cv2.rectangle(t, (int(box[0] * s), int(box[1] * sy)), (int(box[2] * s), int(box[3] * sy)), (0, 255, 255), 1)
        cv2.putText(t, text, (4, 194), 0, .42, (0, 0, 0), 3)
        cv2.putText(t, text, (4, 194), 0, .42, (0, 255, 0), 1)
        tiles.append(t)
    while len(tiles) % cols:
        tiles.append(np.zeros((200, 320, 3), np.uint8))
    return cv2.imencode(".jpg", np.vstack([np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)]))[1].tobytes()


def speed(threads):
    import openvino as ov
    core, out = ov.Core(), {}
    xml = glob.glob(HERE + "/model/*.xml")[0]
    for size in (640,):          # the exported model only takes this size
        for th in sorted({threads, 4}):
            key = f"{size}px, {th} kerner"
            try:
                m = core.read_model(xml)
                if size != 640:
                    m.reshape([1, 3, size, size])
                c = core.compile_model(m, "CPU", {"PERFORMANCE_HINT": "LATENCY", "INFERENCE_NUM_THREADS": th})
                x = np.random.rand(1, 3, size, size).astype(np.float32)
                c(x)
                ts = []
                for _ in range(12):
                    t = time.perf_counter()
                    c(x)
                    ts.append((time.perf_counter() - t) * 1000)
                out[key] = {"ms_median": round(sorted(ts)[6]), "ms_max": round(max(ts)), "temp": temp()}
            except Exception as exc:  # noqa: BLE001
                out[key] = {"fejl": str(exc)[:160]}
            R["hastighed"] = out


def main():
    threads = 2
    try:
        threads = int(json.load(open("/data/options.json")).get("threads", 2))
    except OSError:
        pass
    R.update(temp_foer=temp(), load_foer=os.getloadavg(), maskine=os.uname().machine)
    speed(threads)
    det = Detector(HERE + "/model", "CPU", 640, "LATENCY", 1, threads)
    rnd = random.Random(7)
    hits, false, samples = [], [], []
    for cam, xr in CAMS.items():
        for light in LIGHT:
            R["status"] = f"{cam} {light}"
            bgs = backgrounds(cam, light, 30)
            for i, bg in enumerate(bgs):                     # without anybody: false alarms
                found = [(d.group, d.name, round(d.score, 2)) for d in det.detect(bg, .25) if d.group in ("person", "animal", "small_animal")]
                false.append({"cam": cam, "lys": light, "fund": found})
                if found and len([1 for s in samples if s[0] == "falsk"]) < 20:
                    d = max((d for d in det.detect(bg, .25) if d.group in ("person", "animal", "small_animal")), key=lambda d: d.score)
                    samples.append(("falsk", *small(bg, d.box), f"{cam} {light} {d.name} {d.score:.2f}"))
            if not bgs:
                continue
            for size in SIZES:
                for name in SPRITES:
                    for _ in range(2):
                        kind = "person" if name.startswith("person") else "dyr"
                        img, box = paste(rnd.choice(bgs), name, size, light, xr, rnd)
                        whole = best(det.detect(img, .2), box, kind)
                        c, cb = crop(img, box, rnd)
                        cut = best(det.detect(c, .2), cb, kind)
                        hits.append({"cam": cam, "lys": light, "type": kind, "figur": name, "str": size, "helt": whole, "udsnit": cut})
                        if rnd.random() < .12:
                            samples.append(("indsat", *small(img, box), f"{cam} {light} {name} {whole:.2f}/{cut:.2f}"))
            R["temp_nu"] = temp()
            summarize(hits, false)
            del bgs
    for k in ("indsat", "falsk"):
        it = [s[1:] for s in samples if s[0] == k][:40]
        if it:
            SHEETS[k] = sheet(it)
    R.update(status="færdig", temp_efter=temp(), load_efter=os.getloadavg(), ms_pr_billede_i_proeven=round(det.stats_ms))


def summarize(hits, false):
    def rate(rows, mode, c):
        return round(100 * sum(r[mode] >= c for r in rows) / len(rows)) if rows else None
    t = {}
    for kind in WANT:
        for light in LIGHT:
            for size in SIZES:
                rows = [h for h in hits if h["type"] == kind and h["lys"] == light and h["str"] == size]
                t[f"{kind} {light} {round(size * 100)}%"] = {"n": len(rows), **{f"{m} {c}": rate(rows, m, c) for m in ("helt", "udsnit") for c in CONF}}
    R["fundet_pct"] = t
    R["fundet_pr_kamera_pct (str>=16%, udsnit, 0.4)"] = {
        f"{cam} {l} {k}": rate([h for h in hits if (h["cam"], h["lys"], h["type"]) == (cam, l, k) and h["str"] >= .16], "udsnit", .4)
        for cam in CAMS for l in LIGHT for k in WANT}
    R["falske"] = {f"{cam} {l}": {"tomme_billeder": sum(f["cam"] == cam and f["lys"] == l for f in false),
                                  **{str(c): sum(f["cam"] == cam and f["lys"] == l and any(x[2] >= c for x in f["fund"]) for f in false) for c in CONF},
                                  "hvad": sorted({x[1] for f in false if f["cam"] == cam and f["lys"] == l for x in f["fund"]})}
                   for cam in CAMS for l in LIGHT}


class H(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        m = re.search(r"(indsat|falsk)\.jpg", self.path)
        if m and m.group(1) in SHEETS:
            body, typ = SHEETS[m.group(1)], "image/jpeg"
        elif "json" in self.path:
            body, typ = json.dumps(R, ensure_ascii=False).encode(), "application/json; charset=utf-8"
        else:
            body = ("<meta charset=utf-8><h3>hassnvr modelprøve</h3><pre>" + json.dumps(R, ensure_ascii=False, indent=1)
                    + "</pre>" + "".join(f"<h4>{k}</h4><img src='{k}.jpg'>" for k in SHEETS)).encode()
            typ = "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", typ)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def guarded():
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        R.update(status="fejl", fejl=repr(exc))
    print(json.dumps({k: v for k, v in R.items() if k in ("status", "hastighed", "falske", "fejl")}, ensure_ascii=False))


try:
    open("/proc/self/oom_score_adj", "w").write("1000")      # if memory runs out anyway: this one goes first
except OSError:
    pass
threading.Thread(target=guard, daemon=True).start()
threading.Thread(target=guarded, daemon=True).start()
ThreadingHTTPServer(("0.0.0.0", 8098), H).serve_forever()
