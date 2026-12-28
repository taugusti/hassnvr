"""K. Vemmingbund: Foscam- og ONVIF-kameraer (0.17.x)"""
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
    """K1 Foscam-kamera kan tilføjes som type Foscam (/videoMain, /videoSub), optager og vises på væggen"""
    pg = page().open("cameras", 2500)
    add_in_ui(pg, "Foscam", FOSCAM_HOST, "foscam", "#f-onvif_port", FOSCAM_PORT)
    wait_for(lambda: cam("foscam") and cam("foscam")["recorder"]["state"] == "recording", 40, what="optager")
    c = cfg("foscam")
    assert c["type"] == "foscam"
    assert pg.js("$('#f-state').innerText").startswith("✓ Gemt")
    pg.js("show('video')"); pg.wait(5000)
    rgb = pg.js("__colour(document.querySelector(\"#wall .tile[data-id='foscam'] img\"))")
    assert colour_is(rgb, "foscam"), rgb


def test_k2(page):
    """K2 Er bevægelsesdetektering slået fra i kameraet, står det på kamerakortet; knappen slår den til"""
    wait_for(lambda: (cam("foscam").get("camera_ai") or {}).get("state") == "fejl", 30, what="fejl vist")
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
    assert all(st["set"][f"schedule{i}"] != "0" for i in range(7)), "tom tidsplan blev ikke udfyldt"
    wait_for(lambda: cam("foscam")["camera_ai"]["state"] == "forbundet", 60, 2, "forbundet")


def test_k3(world):
    """K3 Foscam-bevægelse giver en "bevægelse"-hændelse, som afsluttes når bevægelsen stopper"""
    t0 = time.time() - 1
    fake(f"/_test/foscam/{FOSCAM_PORT}", {"motion": True})
    evs = lambda: api(f"api/events?camera=foscam&start={t0}&end={time.time() + 60}")  # noqa: E731
    wait_for(lambda: [e for e in evs() if e["label"] == "bevægelse"], 15, what="hændelse")
    time.sleep(5)
    fake(f"/_test/foscam/{FOSCAM_PORT}", {"motion": False})
    ev = wait_for(lambda: [e for e in evs() if e["end"]], 15, what="afsluttet")[0]
    assert 3 <= ev["end"] - ev["start"] <= 12, ev


def test_k4(world):
    """K4 Forkert kodeord på Foscam giver en dansk fejl, og kodeordet vises aldrig"""
    c = cfg("foscam")
    http("POST", BASE + "api/config/cameras", {**c, "password": "forkert-kode-42"})
    try:
        wait_for(lambda: "forkert brugernavn eller kodeord" in ((cam("foscam") or {}).get("camera_ai") or {}).get("error", ""),
                 60, 2, "fejl")
        raw = json.dumps(api("api/cameras")) + json.dumps(api("api/status")) + json.dumps(api("api/config/cameras"))
        assert "forkert-kode-42" not in raw
    finally:
        http("POST", BASE + "api/config/cameras", {**c, "password": "test"})
    wait_for(lambda: cam("foscam")["camera_ai"]["state"] == "forbundet", 90, 2, "forbundet igen")
    import os
    from conftest import OUT
    assert "forkert-kode-42" not in open(os.path.join(OUT, "hassnvr.log"), errors="replace").read()


def test_k5(page):
    """K5 ONVIF-kamera: adresserne hentes fra kameraet med vores IP; største = hovedstrøm"""
    pg = page().open("cameras", 2500)
    add_in_ui(pg, "Onvif", ONVIF_HOST, "onvif", "#f-onvif_port", ONVIF_PORT)
    wait_for(lambda: cfg("onvif"), 40, what="gemt")
    c = cfg("onvif")
    assert c["url"] == f"rtsp://{ONVIF_HOST}:554/main", c["url"]
    wait_for(lambda: cam("onvif")["recorder"]["state"] == "recording", 40, what="optager")


def test_k6(world):
    """K6 ONVIF: en delstrøm der ikke giver video springes over; den mindste der virker bruges på væggen"""
    c = cfg("onvif")
    assert c["sub_url"] == f"rtsp://{ONVIF_HOST}:554/sub", c["sub_url"]


def test_k7(page):
    """K7 Et slået-fra kamera testes også ved Gem, så en fejl vises, og der står at det ikke optager"""
    pg = page().open("cameras", 2500)
    pg.p.click("#cam-add")
    pg.p.fill("#f-name", "Slukket")
    pg.p.fill("#f-host", "127.0.0.8")              # nothing answers there
    pg.p.fill("#f-password", "test")
    pg.p.click("#cam-form details summary")
    pg.p.uncheck("#f-enabled")
    pg.p.click("#f-save")
    pg.p.wait_for_selector("#f-result .bad", timeout=30000)
    wait_for(lambda: cfg("slukket"), 20, what="gemt alligevel")       # the confirm() was answered yes
    pg.wait(1500)
    assert "slået fra" in pg.js("$('#f-state').innerText")
    assert not any(c["id"] == "slukket" and c.get("recorder", {}).get("state") == "recording" for c in api("api/cameras"))


def test_k9(page):
    """K9 Foscam: følsomheden vises med kameraets egne trin og kan ændres i kameraet"""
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
    """K10 ONVIF: følsomheden (0–100) læses og ændres i kameraet"""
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
    """K11 Uden AI-detektor: et kamera der optager ved hændelser, gemmer kun omkring kameraets egen bevægelse"""
    c = cfg("foscam")
    t_switch = time.time()
    http("POST", BASE + "api/config/cameras", {**c, "record": "events"})
    try:
        time.sleep(25)
        t0 = time.time()
        fake(f"/_test/foscam/{FOSCAM_PORT}", {"motion": True}); time.sleep(4)
        fake(f"/_test/foscam/{FOSCAM_PORT}", {"motion": False})
        ev = wait_for(lambda: [e for e in api(f"api/events?camera=foscam&start={t0 - 1}&end={time.time() + 60}")
                               if e["end"]], 20, what="Foscam-hændelse")[0]
        time.sleep(30)                      # segments after the event are finished
        segs = [s for s in api(f"api/segments?camera=foscam&start={t_switch + 12}&end={time.time()}")
                if s["start"] > t_switch + 12]
        near = lambda s: s["end"] >= ev["start"] - 15 and s["start"] <= ev["end"] + 15  # noqa: E731
        assert any(near(s) for s in segs), "optagelsen ved hændelsen mangler"
        assert all(near(s) for s in segs), [(round(s["start"] - ev["start"]), round(s["end"] - ev["start"])) for s in segs]
    finally:
        http("POST", BASE + "api/config/cameras", {**c, "record": "continuous"})


def test_k12(world):
    """K12 Forsvinder AI-detektoren (sensor bliver "unavailable"), laves ingen hændelse, og optagelsen fortsætter"""
    t0 = time.time() - 1
    fake("/_test/state", {"entity_id": "binary_sensor.test_have", "state": "unavailable"})
    time.sleep(5)
    assert not [e for e in api(f"api/events?camera=have&start={t0}&end={time.time() + 60}")], "hændelse fra unavailable"
    assert cam("have")["recorder"]["state"] == "recording"
    fake("/_test/state", {"entity_id": "binary_sensor.test_have", "state": "on"})
    wait_for(lambda: api(f"api/events?camera=have&start={t0}&end={time.time() + 60}"), 15, what="hændelse efter retur")
    fake("/_test/state", {"entity_id": "binary_sensor.test_have", "state": "off"})


def test_k13(page, world):
    """K13 Et kodeord inde i RTSP-adressen (fx /user=…_password=…) vises aldrig, og adressen virker stadig efter Gem"""
    import os
    from conftest import SECRET_HOST, OUT
    secret = "hemmelig42"
    url = f"rtsp://{SECRET_HOST}:554/user=admin_password={secret}_channel=0_stream=0.sdp"
    http("POST", BASE + "api/config/cameras", {"name": "Kode i URL", "host": SECRET_HOST, "type": "onvif",
                                               "url": url, "sub_url": url.replace("stream=0", "stream=1")})
    wait_for(lambda: cam("kode_i_url") and cam("kode_i_url")["recorder"]["state"] == "recording", 40, what="optager")
    def leaks():
        raw = json.dumps(api("api/config/cameras")) + json.dumps(api("api/cameras")) + json.dumps(api("api/status"))
        return secret in raw
    assert not leaks(), "kodeordet sendes til browseren"
    assert "password=***" in cfg("kode_i_url")["url"]
    # change the name in the form (the form holds the hidden address) – the real address must survive
    pg = page().open("cameras", 2500)
    pg.p.click(".camcard[data-id='kode_i_url']"); pg.wait(500)
    pg.p.click("#f-test")
    pg.p.wait_for_selector("#f-result img", timeout=20000)
    pg.p.fill("#f-name", "Kode i URL 2")
    pg.p.click("#f-save")
    wait_for(lambda: cfg("kode_i_url")["name"] == "Kode i URL 2", 20, what="gemt")
    stored = json.load(open(os.path.join(world["data"], "cameras.json")))
    c = next(c for c in stored if c["id"] == "kode_i_url")
    assert c["url"] == url and secret in c["sub_url"], "den rigtige adresse blev overskrevet"
    assert not leaks()
    assert secret not in open(os.path.join(OUT, "hassnvr.log"), errors="replace").read(), "kodeordet står i loggen"
    http("DELETE", BASE + "api/config/cameras/kode_i_url")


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
    """K14 Foscam: blinde zoner klikkes af på kamerabilledet, gemmes i kameraet og kan fjernes igen"""
    pg = page().open("cameras", 2500)
    open_zones(pg, "foscam")
    assert pg.js("document.querySelectorAll('.zone-grid div').length") == 100
    assert colour_is(pg.js("__colour(document.querySelector('.zone-pic img'))"), "foscam"), "forkert kamera i billedet"
    assert pg.js("document.querySelector('.zones-save').disabled"), "intet er ændret endnu"
    for col, row in ((0, 0), (3, 0), (9, 9)):
        pg.p.mouse.click(*field(pg, 10, 10, col, row))
    pg.shot("k14_foscam_zoner")
    save_zones(pg)
    st = fake(f"/_test/foscam/{FOSCAM_PORT}", {})
    assert st["area"] == {**{f"area{i}": "1023" for i in range(10)}, "area0": str(1023 - 1 - 8), "area9": "511"}, st["area"]
    assert st["sensitivity"] == "2" and st["enabled"], "resten af indstillingerne skal være uændret"
    pg = page().open("cameras", 2500)                              # read back from the camera in a new page
    open_zones(pg, "foscam")
    assert pg.js("[...document.querySelectorAll('.zone-grid div.blind')].map(d => +d.dataset.i)") == [0, 3, 99]
    assert "3 af 100" in pg.js("document.querySelector('.zones-open').textContent")
    pg.p.click("#f-motion button:has-text('Ingen blinde zoner')")
    save_zones(pg)
    assert set(fake(f"/_test/foscam/{FOSCAM_PORT}", {})["area"].values()) == {"1023"}


def test_k15(page):
    """K15 ONVIF: blinde zoner trækkes op på kamerabilledet og gemmes i kameraets eget gitter (22×18)"""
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
    assert st["sensitivity"] == "80", "følsomheden skal være uændret"


def test_k16(page):
    """K16 Zoner: alt kan ikke gøres blindt, og et kamera uden zoner viser stadig sin følsomhed"""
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
    """K17 Zoner på telefon: hele billedet er synligt i bredden, og et tryk skifter et felt"""
    pg = page(width=390, height=800, mobile=True).open("cameras", 2500)
    open_zones(pg, "onvif")
    b = pg.p.locator("#f-motion .zone-pic").bounding_box()
    assert b["x"] >= 0 and b["x"] + b["width"] <= 390, b
    n = pg.js("document.querySelectorAll('.zone-grid div.blind').length")
    pg.p.touchscreen.tap(*field(pg, 22, 18, 12, 9))
    assert pg.js("document.querySelectorAll('.zone-grid div.blind').length") == n + 1
