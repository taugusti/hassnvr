"""A. Start-up and basics"""
import time

from conftest import api, wait_for, BASE, http


def test_a1(world):
    """A1 hassnvr answers, shows its version and has the 4 test cameras"""
    st = api("api/status")
    assert st["version"]
    assert sorted(c["id"] for c in api("api/cameras")) == ["dor", "have", "indkorsel", "offline"]


def test_a2(world):
    """A2 The 3 working cameras record; Offline reports an error with a Danish explanation"""
    def ok():
        cams = {c["id"]: c for c in api("api/cameras")}
        return all(cams[c]["recorder"]["state"] == "recording" for c in ("indkorsel", "have", "dor")) and cams
    cams = wait_for(ok, 30, what="3 cameras recording")
    off = cams["offline"]
    assert off["check"] and not off["check"]["ok"]
    assert any(w in off["check"]["error"] for w in ("kameraet", "svarer", "afviser")), off["check"]["error"]


def test_a3(world):
    """A3 The camera check finds codec and resolution (h264 640×360)"""
    cams = wait_for(lambda: [c for c in api("api/cameras") if c["id"] in ("indkorsel", "have", "dor")
                             and c.get("check") and c["check"].get("ok")], 30, what="kameratjek")
    for c in cams:
        assert (c["check"]["codec"], c["check"]["width"], c["check"]["height"]) == ("h264", 640, 360), c["check"]


def test_a4(world):
    """A4 Cameras recording all the time get new recordings continuously, and the files can be fetched"""
    def segs():
        return api(f"api/segments?camera=dor&start={time.time() - 600}&end={time.time() + 60}")
    before = len(segs())
    wait_for(lambda: len(segs()) > before, 25, what="nyt segment")
    s = segs()[-1]
    status, body = http("GET", BASE + "rec/" + s["path"])
    assert status == 200 and body[4:8] == b"ftyp"
    import subprocess, tempfile
    with tempfile.NamedTemporaryFile(suffix=".mp4") as f:
        f.write(body); f.flush()
        dur = float(subprocess.run(["/usr/bin/ffprobe", "-v", "error", "-show_entries", "format=duration",
                                    "-of", "csv=p=0", f.name], capture_output=True, text=True).stdout.strip() or 0)
    assert dur >= 5, f"segment varer kun {dur} s"


def test_a5(world):
    """A5 Frame rate and key frames are measured (10 fps, key frame every 2 s)"""
    http("POST", BASE + "api/streaminfo", {})
    def measured():
        c = next(c for c in api("api/cameras") if c["id"] == "have")
        m = (c.get("stream") or {}).get("main")
        return m if m and m.get("at") else None
    m = wait_for(measured, 90, 3, "measurement")
    assert m["ok"] and abs(m["fps"] - 10) < 1.5 and m["gop"] and abs(m["gop"] - 2) < 0.6, m
