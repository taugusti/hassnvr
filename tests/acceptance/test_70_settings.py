"""F. Settings"""
import time

from conftest import api, fake, wait_for, colour_is, NEW_HOST


def card(pg, cid):
    return pg.js("(id) => { const c = document.querySelector(`.camcard[data-id='${id}']`); return c ? c.innerText : null; }", cid)


def test_f1(page):
    """F1 Version at the top, Visning for mig (Enkel/Avanceret), storage with a bar"""
    pg = page().open("cameras", 2500)
    txt = pg.js("$('#sys-summary').innerText")
    assert txt.strip().startswith("hassnvr acceptance"), txt[:80]
    assert "Visning for mig" in txt and "Enkel" in txt and "Avanceret" in txt
    assert pg.js("document.querySelector('input[name=uimode][value=advanced]').checked")
    assert "Lager" in txt and pg.js("!!document.querySelector('#sys-summary .bar div')")


def test_f2(page):
    """F2 Camera cards with picture, name, IP, type, codec and recording status; Offline with its error in red"""
    pg = page().open("cameras", 4000)
    have = card(pg, "have")
    assert "Have" in have and "127.0.0.2" in have and "hikvision" in have and "H264 640×360" in have and "optager" in have, have
    assert pg.js("document.querySelector(\".camcard[data-id='have'] img\").naturalWidth") > 0
    off = card(pg, "offline")
    assert "❌" in off, off
    assert pg.js("!!document.querySelector(\".camcard[data-id='offline'] .bad\")")
    assert not pg.js("!!document.querySelector(\".camcard[data-id='dor'] .rec .bad\")")


def test_f3(page):
    """F3 Add a camera: Vis billede shows the picture, Gem saves and the camera appears on the wall"""
    pg = page().open("cameras", 2500)
    pg.p.click("#cam-add")
    pg.p.fill("#f-name", "Nyt")
    pg.p.fill("#f-host", NEW_HOST)
    pg.p.select_option("#f-type", "hikvision")
    pg.p.fill("#f-password", "test")
    pg.p.click("#f-test")
    pg.p.wait_for_selector("#f-result img", timeout=20000)
    assert "Forbindelse OK" in pg.js("$('#f-result').innerText")
    assert colour_is(pg.js("__colour(document.querySelector('#f-result img'))"), "nyt")
    pg.p.click("#f-save")
    wait_for(lambda: any(c["id"] == "nyt" for c in api("api/cameras")), 30, what="saved")
    wait_for(lambda: next(c for c in api("api/cameras") if c["id"] == "nyt")["recorder"]["state"] == "recording", 30,
             what="recording")
    pg.js("show('video')"); pg.wait(5000)
    rgb = pg.js("__colour(document.querySelector(\"#wall .tile[data-id='nyt'] img\"))")
    assert colour_is(rgb, "nyt"), rgb


def test_f4(page):
    """F4 Editing a camera (name) takes effect without the other cameras stopping recording"""
    before = {c["id"]: c["recorder"].get("restarts", 0) for c in api("api/cameras")}
    pg = page().open("cameras", 2500)
    pg.p.click(".camcard[data-id='nyt']"); pg.wait(500)
    pg.p.fill("#f-name", "Nyt 2")
    pg.p.click("#f-save")
    wait_for(lambda: any(c["name"] == "Nyt 2" for c in api("api/cameras")), 30, what="renamed")
    time.sleep(3)
    after = {c["id"]: c for c in api("api/cameras")}
    for cid in ("have", "dor"):
        assert after[cid]["recorder"]["state"] == "recording"
        assert after[cid]["recorder"].get("restarts", 0) == before[cid], cid


def test_f5(page):
    """F5 Two cameras with the same IP are refused with an understandable message"""
    pg = page().open("cameras", 2500)
    pg.p.click("#cam-add")
    pg.p.fill("#f-name", "Dublet")
    pg.p.fill("#f-host", "127.0.0.2")
    pg.p.fill("#f-password", "test")
    pg.p.click("#f-save"); pg.wait(6000)
    msg = pg.js("$('#f-result').innerText")
    assert "127.0.0.2" in msg or "allerede" in msg.lower() or "samme" in msg.lower(), msg
    assert not any(c["name"] == "Dublet" for c in api("api/cameras"))


def test_f6(page):
    """F6 Deleting a camera removes it from the wall and the list"""
    pg = page().open("cameras", 2500)
    pg.p.click(".camcard[data-id='nyt']"); pg.wait(500)
    pg.p.click("#f-delete")                       # the confirm() is answered yes by the test page
    wait_for(lambda: not any(c["id"] == "nyt" for c in api("api/cameras")), 20, what="deleted")
    pg.wait(1000)
    assert card(pg, "nyt") is None
    pg.js("show('video')"); pg.wait(1500)
    assert not pg.js("!!document.querySelector(\"#wall .tile[data-id='nyt']\")")


def test_f7(world):
    """F7 Passwords are never sent back to the browser"""
    import json
    raw = json.dumps(api("api/config/cameras")) + json.dumps(api("api/cameras")) + json.dumps(api("api/status"))
    assert "password\": \"" not in raw.replace("has_password", "")
    assert "test@" not in raw and ":test" not in raw


def test_f8(page):
    """F8 If the NVR loses its connection to HA's events, a red warning is shown at the top"""
    fake("/_test/ws", {"down": True})
    try:
        wait_for(lambda: not api("api/status")["events"]["connected"], 40, what="disconnected")
        pg = page().open("cameras", 2500)
        assert "ingen hændelser fra Home Assistant" in pg.js("$('#sys-summary').innerText")
    finally:
        fake("/_test/ws", {"down": False})
    wait_for(lambda: api("api/status")["events"]["connected"], 90, 2, "connected again")
