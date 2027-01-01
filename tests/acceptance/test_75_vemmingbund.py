"""K. Vemmingbund: Foscam and ONVIF cameras (0.17.x)"""
import json
import time

from conftest import (api, fake, wait_for, colour_is, FOSCAM_HOST, FOSCAM_PORT, ONVIF_HOST, ONVIF_PORT, BASE, http)


def cam(cid):
    return next((c for c in api("api/cameras") if c["id"] == cid), None)


def cfg(cid):
    return next((c for c in api("api/config/cameras")["cameras"] if c["id"] == cid), None)


def add_in_ui(pg, name, host, typ, port_field=None, port=None):
    pg.p.click("#cam-add")
    pg.p.fill("#f-name", name)
    pg.p.fill("#f-host", host)
    pg.p.select_option("#f-type", typ)
    pg.p.fill("#f-password", "test")
    if port_field:
        pg.p.click("#cam-form details summary")
        pg.p.fill(port_field, str(port))
    pg.p.click("#f-save")


def test_k1(page):
    """K1 A Foscam camera can be added as type Foscam (/videoMain, /videoSub), records and is shown on the wall"""
    pg = page().open("cameras", 2500)
    add_in_ui(pg, "Foscam", FOSCAM_HOST, "foscam", "#f-onvif_port", FOSCAM_PORT)
    wait_for(lambda: cam("foscam") and cam("foscam")["recorder"]["state"] == "recording", 40, what="recording")
    c = cfg("foscam")
    assert c["type"] == "foscam"
    assert pg.js("$('#f-state').innerText").startswith("✓ Gemt")
    pg.js("show('video')"); pg.wait(5000)
    rgb = pg.js("__colour(document.querySelector(\"#wall .tile[data-id='foscam'] img\"))")
    assert colour_is(rgb, "foscam"), rgb


def test_k2(page):
    """K2 If motion detection is off in the camera, the camera card says so; the button switches it on"""
    wait_for(lambda: (cam("foscam").get("camera_ai") or {}).get("state") == "fejl", 30, what="error shown")
    pg = page().open("cameras", 3000)
    txt = pg.js("document.querySelector(\".camcard[data-id='foscam']\").innerText")
    assert "bevægelsesdetektering er slået fra i kameraet" in txt, txt
    pg.p.click(".camcard[data-id='foscam']")
    pg.p.wait_for_selector("#f-motion button", timeout=15000)
    assert "Bevægelse er slået fra i kameraet" in pg.js("$('#f-motion').innerText")
    pg.p.click("#f-motion button:has-text('Slå bevægelse til')")
    pg.p.wait_for_selector("#f-motion .ok:has-text('Gemt i kameraet')", timeout=15000)
    st = fake(f"/_test/foscam/{FOSCAM_PORT}", {})
    assert st["enabled"] and st["set"]["isEnable"] == "1"
    assert all(st["set"][f"schedule{i}"] != "0" for i in range(7)), "empty schedule was not filled in"
    wait_for(lambda: cam("foscam")["camera_ai"]["state"] == "forbundet", 60, 2, "connected")


def test_k3(world):
    """K3 Foscam motion gives a "bevægelse" event, which ends when the motion stops"""
    t0 = time.time() - 1
    fake(f"/_test/foscam/{FOSCAM_PORT}", {"motion": True})
    evs = lambda: api(f"api/events?camera=foscam&start={t0}&end={time.time() + 60}")  # noqa: E731
    wait_for(lambda: [e for e in evs() if e["label"] == "bevægelse"], 15, what="event")
    time.sleep(5)
    fake(f"/_test/foscam/{FOSCAM_PORT}", {"motion": False})
    ev = wait_for(lambda: [e for e in evs() if e["end"]], 15, what="afsluttet")[0]
    assert 3 <= ev["end"] - ev["start"] <= 12, ev


def test_k4(world):
    """K4 A wrong password on Foscam gives a Danish error, and the password is never shown"""
    c = cfg("foscam")
    http("POST", BASE + "api/config/cameras", {**c, "password": "forkert-kode-42"})
    try:
        wait_for(lambda: "forkert brugernavn eller kodeord" in ((cam("foscam") or {}).get("camera_ai") or {}).get("error", ""),
                 60, 2, "error")
        raw = json.dumps(api("api/cameras")) + json.dumps(api("api/status")) + json.dumps(api("api/config/cameras"))
        assert "forkert-kode-42" not in raw
    finally:
        http("POST", BASE + "api/config/cameras", {**c, "password": "test"})
    wait_for(lambda: cam("foscam")["camera_ai"]["state"] == "forbundet", 90, 2, "connected again")
    import os
    from conftest import OUT
    assert "forkert-kode-42" not in open(os.path.join(OUT, "hassnvr.log"), errors="replace").read()


def test_k5(page):
    """K5 ONVIF camera: the addresses are fetched from the camera with our IP; largest = main stream"""
    pg = page().open("cameras", 2500)
    add_in_ui(pg, "Onvif", ONVIF_HOST, "onvif", "#f-onvif_port", ONVIF_PORT)
    wait_for(lambda: cfg("onvif"), 40, what="saved")
    c = cfg("onvif")
    assert c["url"] == f"rtsp://{ONVIF_HOST}:554/main", c["url"]
    wait_for(lambda: cam("onvif")["recorder"]["state"] == "recording", 40, what="recording")


def test_k6(world):
    """K6 ONVIF: a sub stream that gives no video is skipped; the smallest one that works is used on the wall"""
    c = cfg("onvif")
    assert c["sub_url"] == f"rtsp://{ONVIF_HOST}:554/sub", c["sub_url"]


def test_k7(page):
    """K7 A switched-off camera is also tested on Save, so an error is shown, and it says that it does not record"""
    pg = page().open("cameras", 2500)
    pg.p.click("#cam-add")
    pg.p.fill("#f-name", "Slukket")
    pg.p.fill("#f-host", "127.0.0.8")              # nothing answers there
    pg.p.fill("#f-password", "test")
    pg.p.click("#cam-form details summary")
    pg.p.uncheck("#f-enabled")
    pg.p.click("#f-save")
    pg.p.wait_for_selector("#f-result .bad", timeout=30000)
    wait_for(lambda: cfg("slukket"), 20, what="saved anyway")       # the confirm() was answered yes
    pg.wait(1500)
    assert "slået fra" in pg.js("$('#f-state').innerText")
    assert not any(c["id"] == "slukket" and c.get("recorder", {}).get("state") == "recording" for c in api("api/cameras"))


def test_k9(page):
    """K9 Foscam: the sensitivity is shown with the camera's own steps and can be changed in the camera"""
    pg = page().open("cameras", 2500)
    pg.p.click(".camcard[data-id='foscam']")
    pg.p.wait_for_selector("#f-motion select", timeout=15000)
    opts = pg.js("[...document.querySelectorAll('#f-motion select option')].map(o => o.textContent)")
    assert opts == ["Lavest", "Lavere", "Lav", "Mellem", "Høj"], opts
    assert pg.js("$('#f-motion select').value") == "1"
    pg.p.select_option("#f-motion select", "2")
    pg.p.click("#f-motion button:has-text('Gem følsomhed')")
    pg.p.wait_for_selector("#f-motion .ok:has-text('Gemt i kameraet')", timeout=15000)
    st = fake(f"/_test/foscam/{FOSCAM_PORT}", {})
    assert st["sensitivity"] == "2" and st["enabled"], st


def test_k10(page):
    """K10 ONVIF: the sensitivity (0–100) is read and changed in the camera"""
    pg = page().open("cameras", 2500)
    pg.p.click(".camcard[data-id='onvif']")
    pg.p.wait_for_selector("#f-motion input[type=number]", timeout=15000)
    assert pg.js("$('#f-motion input').value") == "50"
    pg.p.fill("#f-motion input", "80")
    pg.p.click("#f-motion button:has-text('Gem følsomhed')")
    pg.p.wait_for_selector("#f-motion .ok:has-text('Gemt i kameraet')", timeout=15000)
    assert fake(f"/_test/onvif/{ONVIF_PORT}", {})["sensitivity"] == "80"


# ---- Vemmingbund has no NUC: no AI detector, events only from the cameras themselves ----

def test_k11(world):
    """K11 Without the AI detector: a camera recording on events keeps only the recording around the camera's own motion"""
    c = cfg("foscam")
    t_switch = time.time()
    http("POST", BASE + "api/config/cameras", {**c, "record": "events"})
    try:
        time.sleep(25)
        t0 = time.time()
        fake(f"/_test/foscam/{FOSCAM_PORT}", {"motion": True}); time.sleep(4)
        fake(f"/_test/foscam/{FOSCAM_PORT}", {"motion": False})
        ev = wait_for(lambda: [e for e in api(f"api/events?camera=foscam&start={t0 - 1}&end={time.time() + 60}")
                               if e["end"]], 20, what="Foscam event")[0]
        time.sleep(30)                      # segments after the event are finished
        segs = [s for s in api(f"api/segments?camera=foscam&start={t_switch + 12}&end={time.time()}")
                if s["start"] > t_switch + 12]
        near = lambda s: s["end"] >= ev["start"] - 15 and s["start"] <= ev["end"] + 15  # noqa: E731
        assert any(near(s) for s in segs), "the recording at the event is missing"
        assert all(near(s) for s in segs), [(round(s["start"] - ev["start"]), round(s["end"] - ev["start"])) for s in segs]
    finally:
        http("POST", BASE + "api/config/cameras", {**c, "record": "continuous"})


def test_k12(world):
    """K12 If the AI detector disappears (sensor becomes "unavailable"), no event is made, and recording goes on"""
    t0 = time.time() - 1
    fake("/_test/state", {"entity_id": "binary_sensor.test_have", "state": "unavailable"})
    time.sleep(5)
    assert not [e for e in api(f"api/events?camera=have&start={t0}&end={time.time() + 60}")], "event from unavailable"
    assert cam("have")["recorder"]["state"] == "recording"
    fake("/_test/state", {"entity_id": "binary_sensor.test_have", "state": "on"})
    wait_for(lambda: api(f"api/events?camera=have&start={t0}&end={time.time() + 60}"), 15, what="event after return")
    fake("/_test/state", {"entity_id": "binary_sensor.test_have", "state": "off"})


def test_k13(page, world):
    """K13 A password inside the RTSP address (e.g. /user=…_password=…) is never shown, and the address still works after Save"""
    import os
    from conftest import SECRET_HOST, OUT
    secret = "hemmelig42"
    url = f"rtsp://{SECRET_HOST}:554/user=admin_password={secret}_channel=0_stream=0.sdp"
    http("POST", BASE + "api/config/cameras", {"name": "Kode i URL", "host": SECRET_HOST, "type": "onvif",
                                               "url": url, "sub_url": url.replace("stream=0", "stream=1")})
    wait_for(lambda: cam("kode_i_url") and cam("kode_i_url")["recorder"]["state"] == "recording", 40, what="recording")
    def leaks():
        raw = json.dumps(api("api/config/cameras")) + json.dumps(api("api/cameras")) + json.dumps(api("api/status"))
        return secret in raw
    assert not leaks(), "the password is sent to the browser"
    assert "password=***" in cfg("kode_i_url")["url"]
    # change the name in the form (the form holds the hidden address) – the real address must survive
    pg = page().open("cameras", 2500)
    pg.p.click(".camcard[data-id='kode_i_url']"); pg.wait(500)
    pg.p.click("#f-test")
    pg.p.wait_for_selector("#f-result img", timeout=20000)
    pg.p.fill("#f-name", "Kode i URL 2")
    pg.p.click("#f-save")
    wait_for(lambda: cfg("kode_i_url")["name"] == "Kode i URL 2", 20, what="saved")
    stored = json.load(open(os.path.join(world["data"], "cameras.json")))
    c = next(c for c in stored if c["id"] == "kode_i_url")
    assert c["url"] == url and secret in c["sub_url"], "the real address was overwritten"
    assert not leaks()
    assert secret not in open(os.path.join(OUT, "hassnvr.log"), errors="replace").read(), "the password is in the log"
    http("DELETE", BASE + "api/config/cameras/kode_i_url")


def test_k19(world):
    """K19 When a camera stops answering, its address in the log (from go2rtc) has no password, wherever the password stands"""
    import os
    from conftest import SECRET_HOST, OUT
    log = lambda: open(os.path.join(OUT, "hassnvr.log"), errors="replace").read()  # noqa: E731
    path = f"{SECRET_HOST}:554/user=admin_password=hem_melig77_channel=0_stream=0.sdp?real_stream"
    http("POST", BASE + "api/config/cameras", {"name": "Log kode", "host": SECRET_HOST, "type": "onvif",
                                               "url": f"rtsp://bruger:hemlig88@{path}", "sub_url": ""})
    try:
        line = wait_for(lambda: [l for l in log().splitlines() if "i/o timeout" in l and "channel=0_stream=0.sdp?real" in l],
                        30, what="go2rtc's log line")[-1]
        assert SECRET_HOST in line and "password=***_channel=0" in line, line      # the rest of the address is still there
        for part in ("hem_melig77", "melig77", "hemlig88"):
            assert part not in log(), "the password is in the log"
    finally:
        http("DELETE", BASE + "api/config/cameras/log_kode")


def open_zones(pg, cid):
    pg.p.click(f".camcard[data-id='{cid}']")
    pg.p.wait_for_selector("#f-motion .zones-open", timeout=15000)
    pg.p.click("#f-motion .zones-open")
    pg.p.wait_for_function("(() => { const i = document.querySelector('#f-motion .zone-pic img'); return i && i.naturalWidth > 0; })()", timeout=15000)
    pg.p.locator("#f-motion .zone-pic").scroll_into_view_if_needed()


def field(pg, cols, rows, col, row):
    """the middle of a field on the screen, from the picture's own size"""
    b = pg.p.locator("#f-motion .zone-pic").bounding_box()
    return b["x"] + b["width"] * (col + .5) / cols, b["y"] + b["height"] * (row + .5) / rows


def save_zones(pg):
    pg.p.click("#f-motion .zones-save")
    pg.p.wait_for_selector("#f-motion .ok:has-text('Gemt i kameraet')", timeout=15000)


def test_k14(page):
    """K14 Foscam: blind zones are clicked on the camera picture, saved in the camera and can be removed again"""
    pg = page().open("cameras", 2500)
    open_zones(pg, "foscam")
    assert pg.js("document.querySelectorAll('.zone-grid div').length") == 100
    assert colour_is(pg.js("__colour(document.querySelector('.zone-pic img'))"), "foscam"), "wrong camera in the picture"
    assert pg.js("document.querySelector('.zones-save').disabled"), "nothing changed yet"
    for col, row in ((0, 0), (3, 0), (9, 9)):
        pg.p.mouse.click(*field(pg, 10, 10, col, row))
    pg.shot("k14_foscam_zoner")
    save_zones(pg)
    st = fake(f"/_test/foscam/{FOSCAM_PORT}", {})
    assert st["area"] == {**{f"area{i}": "1023" for i in range(10)}, "area0": str(1023 - 1 - 8), "area9": "511"}, st["area"]
    assert st["sensitivity"] == "2" and st["enabled"], "the other settings must be unchanged"
    pg = page().open("cameras", 2500)                              # read back from the camera in a new page
    open_zones(pg, "foscam")
    assert pg.js("[...document.querySelectorAll('.zone-grid div.blind')].map(d => +d.dataset.i)") == [0, 3, 99]
    assert "3 af 100" in pg.js("document.querySelector('.zones-open').textContent")
    pg.p.click("#f-motion button:has-text('Ingen blinde zoner')")
    save_zones(pg)
    assert set(fake(f"/_test/foscam/{FOSCAM_PORT}", {})["area"].values()) == {"1023"}


def test_k15(page):
    """K15 ONVIF: blind zones are dragged on the camera picture and saved in the camera's own grid (22×18)"""
    import base64
    pg = page().open("cameras", 2500)
    open_zones(pg, "onvif")
    assert pg.js("document.querySelectorAll('.zone-grid div').length") == 396
    for col in (0, 1):                                             # drag down the two leftmost columns
        pg.p.mouse.move(*field(pg, 22, 18, col, 0)); pg.p.mouse.down()
        pg.p.mouse.move(*field(pg, 22, 18, col, 17), steps=60); pg.p.mouse.up()
    pg.shot("k15_onvif_zoner")
    save_zones(pg)
    st = fake(f"/_test/onvif/{ONVIF_PORT}", {})
    raw, out, i = base64.b64decode(st["cells"]), b"", 0             # PackBits, read independently of the app
    while i < len(raw):
        n = raw[i]
        out, i = (out + raw[i + 1:i + 2 + n], i + 2 + n) if n < 128 else (out + raw[i + 1:i + 2] * (257 - n), i + 2)
    bits = "".join(f"{b:08b}" for b in out)[:396]
    assert bits == ("00" + "1" * 20) * 18, bits
    assert st["sensitivity"] == "80", "the sensitivity must be unchanged"


def test_k16(page):
    """K16 Zones: not everything can be made blind, and a camera without zones still shows its sensitivity"""
    pg = page().open("cameras", 2500)
    open_zones(pg, "foscam")
    for row in range(10):
        pg.p.mouse.move(*field(pg, 10, 10, 0, row)); pg.p.mouse.down()
        pg.p.mouse.move(*field(pg, 10, 10, 9, row), steps=30); pg.p.mouse.up()
    assert pg.js("document.querySelectorAll('.zone-grid div.blind').length") == 100
    assert pg.js("document.querySelector('.zones-save').disabled")
    pg.p.click("#f-motion button:has-text('Fortryd')")
    assert pg.js("document.querySelectorAll('.zone-grid div.blind').length") == 0
    before = fake(f"/_test/onvif/{ONVIF_PORT}", {})["cells"]
    fake(f"/_test/onvif/{ONVIF_PORT}", {"cells": None})
    try:
        pg = page().open("cameras", 2500)
        pg.p.click(".camcard[data-id='onvif']")
        pg.p.wait_for_selector("#f-motion input[type=number]", timeout=15000)
        assert pg.js("$('#f-motion input').value") == "80"
        assert pg.js("document.querySelector('#f-motion .zones-open')") is None
    finally:
        fake(f"/_test/onvif/{ONVIF_PORT}", {"cells": before})


def test_k17(page):
    """K17 Zones on a phone: the whole picture is visible in the width, and a tap toggles a cell"""
    pg = page(width=390, height=800, mobile=True).open("cameras", 2500)
    open_zones(pg, "onvif")
    b = pg.p.locator("#f-motion .zone-pic").bounding_box()
    assert b["x"] >= 0 and b["x"] + b["width"] <= 390, b
    n = pg.js("document.querySelectorAll('.zone-grid div.blind').length")
    pg.p.touchscreen.tap(*field(pg, 22, 18, 12, 9))
    assert pg.js("document.querySelectorAll('.zone-grid div.blind').length") == n + 1
