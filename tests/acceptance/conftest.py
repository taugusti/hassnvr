"""Starts the acceptance-test world once per run:

  fake Home Assistant + fake ONVIF camera (harness/fakes.py)
  hassnvr itself (hassnvr/app/main.py) with ffmpeg/ffprobe/go2rtc replaced by the shims in harness/bin,
  so the "cameras" are the sample videos from harness/samples.py
  a headless Chrome (Playwright)

and collects the results per test-case ID (first word of each test's docstring, e.g. "B2") into
out/report.md, so the run can be read next to SPEC.md.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
APP = os.path.join(REPO, "hassnvr", "app")
sys.path.insert(0, os.path.join(HERE, "harness"))
import samples  # noqa: E402

BASE = "http://127.0.0.1:8099/"        # the ingress port (Home Assistant has checked the user)
LOCAL = "http://127.0.0.1:8098/"       # the local-network port (session cookie, see localaccess.py)
HOME_IP = "80.71.130.7"                # the home's public IP in the test (must not be a private or documentation range)
FAKE = "http://127.0.0.1:18123"
CHROME = os.environ.get("CHROME", "/usr/bin/google-chrome")
OUT = os.path.join(HERE, "out")

# the test cameras: id -> (name, host, type, colour, extra config)
CAMERAS = {
    "indkorsel": ("Indkørsel", "127.0.0.1", "milesight", "blue",
                  {"record": "events", "camera_ai": True, "onvif_port": 18080, "plates": True,
                   "events": "binary_sensor.test_pir=bevægelse"}),
    "have": ("Have", "127.0.0.2", "hikvision", "green",
             {"record": "continuous", "camera_ai": False, "events": "binary_sensor.test_have=person"}),
    "dor": ("Dør", "127.0.0.3", "reolink", "red", {"record": "continuous", "camera_ai": False}),
    "offline": ("Offline", "127.0.0.4", "milesight", "grey", {"record": "continuous", "camera_ai": False}),
}
COLOUR_RGB = {"blue": (31, 79, 191), "green": (31, 159, 63), "red": (191, 47, 47)}
COLOUR_RGB["purple"] = (143, 47, 191)
CAM_RGB = {"indkorsel": COLOUR_RGB["blue"], "have": COLOUR_RGB["green"], "dor": COLOUR_RGB["red"],
           "nyt": COLOUR_RGB["purple"]}
NEW_HOST = "127.0.0.5"
FOSCAM_HOST, FOSCAM_PORT = "127.0.0.6", 18088       # Vemmingbund: Foscam camera (added in K1)
ONVIF_HOST, ONVIF_PORT = "127.0.0.7", 18081         # Vemmingbund: camera type "onvif" (added in K5)
SECRET_HOST = "127.0.0.9"                           # K13: a camera with the password inside its RTSP path
CAM_RGB.update({"foscam": COLOUR_RGB.setdefault("orange", (223, 143, 31)),
                "onvif": COLOUR_RGB.setdefault("cyan", (31, 191, 191))})


def colour_is(rgb, cam, tol=45):
    """True when an average colour is the camera's sample colour (JPEG/H.264 shift colours a little)."""
    want = CAM_RGB[cam]
    return rgb is not None and all(abs(a - b) <= tol for a, b in zip(rgb, want))


def http(method: str, url: str, body=None, headers=None, timeout=30):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        try:
            return r.status, json.loads(raw)
        except ValueError:
            return r.status, raw


def api(path, **kw):
    return http(kw.pop("method", "GET"), BASE + path, **kw)[1]


def fake(path, body=None):
    return http("POST" if body is not None else "GET", FAKE + path, body)[1]


def wait_for(fn, timeout=60, every=0.5, what="condition"):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        try:
            last = fn()
            if last:
                return last
        except Exception as exc:  # noqa: BLE001
            last = exc
        time.sleep(every)
    raise AssertionError(f"timed out waiting for {what} (last: {last!r})")


def world_started():
    """when the app was started (recordings exist from about then)"""
    return _STARTED[0]


_STARTED = [0.0]


@pytest.fixture(scope="session")
def world():
    os.makedirs(OUT, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="hassnvr-at-")
    smp = os.path.join(OUT, "samples")
    stream_map = {"stream": {}, "host": {}, "dead_hosts": []}
    for cid, (name, host, typ, colour, extra) in CAMERAS.items():
        if colour == "grey":
            stream_map["dead_hosts"].append(host)
            continue
        f = samples.make(smp, cid, colour)
        stream_map["stream"][cid] = f
        stream_map["host"][host] = f
    # a camera that is not configured yet: F3 adds it through the settings page
    stream_map["host"][NEW_HOST] = stream_map["stream"]["nyt"] = samples.make(smp, "nyt", "purple")
    stream_map["host"][FOSCAM_HOST] = stream_map["stream"]["foscam"] = samples.make(smp, "foscam", "orange")
    stream_map["host"][ONVIF_HOST] = stream_map["stream"]["onvif"] = samples.make(smp, "onvif", "cyan")
    stream_map["host"][SECRET_HOST] = stream_map["stream"]["kode_i_url"] = samples.make(smp, "kode", "grey")
    stream_map["dead_paths"] = ["/broken"]
    map_file = os.path.join(tmp, "map.json")
    json.dump(stream_map, open(map_file, "w"))
    storage = os.path.join(tmp, "storage")
    os.makedirs(storage)
    opts = {"storage_path": storage, "retention_days": 30, "max_disk_percent": 99, "segment_seconds": 10,
            "pre_event_seconds": 3, "post_event_seconds": 5, "default_username": "admin", "log_level": "info",
            "detector": True, "detector_url": FAKE}
    opts_file = os.path.join(tmp, "options.json")
    json.dump(opts, open(opts_file, "w"))
    env = dict(os.environ,
               PATH=os.path.join(HERE, "harness", "bin") + os.pathsep + os.environ["PATH"],
               HASSNVR_TEST_MAP=map_file, HASSNVR_SUPERVISOR="http://127.0.0.1:18123", SUPERVISOR_TOKEN="test",
               HASSNVR_DATA=os.path.join(tmp, "data"), HASSNVR_CACHE=os.path.join(tmp, "cache"),
               HASSNVR_GO2RTC_CONFIG=os.path.join(tmp, "go2rtc.yaml"),
               HASSNVR_PLATE_DIR=os.path.join(tmp, "plates"), HASSNVR_VERSION="acceptance",
               HASSNVR_HOME_IP=HOME_IP, HASSNVR_CLOCK_EVERY="20", HASSNVR_VERIFY_PAUSE="0.2")
    os.makedirs(env["HASSNVR_DATA"])
    states = {"binary_sensor.test_pir": "off", "binary_sensor.test_have": "off",
              "input_text.egne_nummerplader": "CJ35202,ES73097"}
    procs = []
    log_fakes = open(os.path.join(OUT, "fakes.log"), "w")
    procs.append(subprocess.Popen([sys.executable, os.path.join(HERE, "harness", "fakes.py"),
                                   f"127.0.0.1:18080,{ONVIF_HOST}:{ONVIF_PORT},127.0.0.3:8000", json.dumps(states),
                                   f"{FOSCAM_HOST}:{FOSCAM_PORT}"], stdout=log_fakes, stderr=log_fakes))
    log_app = open(os.path.join(OUT, "hassnvr.log"), "w")
    _STARTED[0] = time.time()
    procs.append(subprocess.Popen([sys.executable, os.path.join(APP, "main.py"), opts_file], cwd=APP, env=env,
                                  stdout=log_app, stderr=log_app))
    try:
        wait_for(lambda: api("api/status"), 30, what="hassnvr to answer")
        for cid, (name, host, typ, colour, extra) in CAMERAS.items():
            http("POST", BASE + "api/config/cameras",
                 {"id": cid, "name": name, "host": host, "type": typ, "username": "admin", "password": "pw", **extra})
        # two complete segments per continuously recording camera
        wait_for(lambda: all(len(api(f"api/segments?camera={c}&start=0&end={time.time() + 60}")) >= 2
                             for c in ("have", "dor")), 60, 2, "recordings")
        yield {"tmp": tmp, "storage": storage, "env": env, "map": stream_map, "data": env["HASSNVR_DATA"]}
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()
        subprocess.run(["pkill", "-f", os.path.join(HERE, "harness", "bin", "go2rtc")])
        shutil.rmtree(tmp, ignore_errors=True)


@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME, args=["--autoplay-policy=no-user-gesture-required"])
        yield b
        b.close()


class Page:
    """A browser page on the NVR with JS errors collected."""

    def __init__(self, browser, width=1400, height=900, mobile=False, user="thomas", headers=None, user_agent=None):
        h = {"X-Remote-User-Id": user} if user else {}        # user=None: not through ingress (local port, M)
        kw = dict(viewport={"width": width, "height": height}, extra_http_headers={**h, **(headers or {})})
        if user_agent:
            kw["user_agent"] = user_agent
        if mobile:
            kw.update(has_touch=True, is_mobile=True)
        self.ctx = browser.new_context(**kw)
        self.p = self.ctx.new_page()
        self.errors: list[str] = []
        self.p.on("pageerror", lambda e: self.errors.append(str(e)))
        self.p.on("dialog", lambda d: d.accept())          # confirm() in the UI: answer yes
        # average colour of the top-left corner of an <img>/<video> (the sample's background colour)
        self.ctx.add_init_script("""
          window.__colour = (el) => {
            if (!el) return null;
            const w = el.videoWidth || el.naturalWidth, h = el.videoHeight || el.naturalHeight;
            if (!w || !h) return null;
            const c = document.createElement('canvas'); c.width = 32; c.height = 18;
            const g = c.getContext('2d'); g.drawImage(el, 0, 0, w * 0.3, h * 0.3, 0, 0, 32, 18);
            const d = g.getImageData(0, 0, 32, 18).data; let r = 0, gg = 0, b = 0, n = 0;
            for (let i = 0; i < d.length; i += 4) { r += d[i]; gg += d[i + 1]; b += d[i + 2]; n++; }
            return [Math.round(r / n), Math.round(gg / n), Math.round(b / n)];
          };
          window.__frames = (v) => v && v.getVideoPlaybackQuality ? v.getVideoPlaybackQuality().totalVideoFrames : 0;
        """)

    def open(self, hash_="video", wait=1500):
        self.p.goto(BASE + "#" + hash_)
        self.p.wait_for_timeout(wait)
        return self

    def js(self, expr, arg=None):
        return self.p.evaluate(expr, arg) if arg is not None else self.p.evaluate(expr)

    def wait(self, ms):
        self.p.wait_for_timeout(ms)

    def shot(self, name):
        self.p.screenshot(path=os.path.join(OUT, f"{name}.png"))

    def close(self):
        self.ctx.close()


@pytest.fixture
def page(world, browser, request):
    pages = []

    def make(**kw):
        pg = Page(browser, **kw)
        pages.append(pg)
        return pg
    yield make
    for pg in pages:
        try:
            pg.shot(request.node.name)
        except Exception:  # noqa: BLE001
            pass
        errs = pg.errors
        pg.close()
        assert not errs, f"JavaScript errors: {errs}"


# ---------------- report ----------------
RESULTS: list[dict] = []


def pytest_runtest_logreport(report):
    if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
        doc = (report.head_line or "")
        RESULTS.append({"nodeid": report.nodeid, "outcome": report.outcome, "secs": round(report.duration, 1),
                        "doc": getattr(report, "_doc", ""), "msg": str(report.longrepr)[-400:] if report.failed else ""})


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    rep._doc = (item.function.__doc__ or "").strip().splitlines()[0] if item.function.__doc__ else item.name


def pytest_sessionfinish(session, exitstatus):
    if not RESULTS:
        return
    os.makedirs(OUT, exist_ok=True)
    import re
    def key(r):
        m = re.match(r"([A-Z])(\d+)", r["doc"])
        return (m.group(1), int(m.group(2))) if m else ("Z", 0)
    RESULTS.sort(key=key)
    ok = sum(r["outcome"] == "passed" for r in RESULTS)
    ver = ""
    try:
        ver = re.search(r'^version:\s*"?([^"\n]+)', open(os.path.join(REPO, "hassnvr", "config.yaml")).read(), re.M).group(1)
    except Exception:  # noqa: BLE001
        pass
    lines = [f"# Acceptance test hassnvr {ver} – result {time.strftime('%Y-%m-%d %H:%M')}", "",
             f"**{ok} of {len(RESULTS)} passed.**", "", "| Status | Test | Time (s) |", "|---|---|---|"]
    for r in RESULTS:
        mark = {"passed": "✅", "failed": "❌", "skipped": "⏭"}.get(r["outcome"], r["outcome"])
        lines.append(f"| {mark} | {r['doc']} | {r['secs']} |")
    fails = [r for r in RESULTS if r["outcome"] == "failed"]
    if fails:
        lines += ["", "## Failures", ""]
        for r in fails:
            lines += [f"### {r['doc']}", "```", r["msg"], "```"]
    open(os.path.join(OUT, "report.md"), "w").write("\n".join(lines) + "\n")
