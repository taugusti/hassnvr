"""N. The cameras' clocks (0.21.0) – uses the K cameras from test_75"""
import re

from conftest import BASE, FOSCAM_PORT, ONVIF_PORT, api, fake, http, wait_for


def clock(cid):
    return next(c for c in api("api/cameras") if c["id"] == cid).get("clock") or {}


def foscam(**kw):
    return fake(f"/_test/foscam/{FOSCAM_PORT}", kw)


def onvif(**kw):
    return fake(f"/_test/onvif/{ONVIF_PORT}", kw)


def set_now(cid):
    return http("POST", BASE + f"api/config/cameras/{cid}/clock", {})[1]


def test_n1(world):
    """N1 Foscam without internet (clock years behind): the clock is set by itself, and the camera's other time settings are kept"""
    wait_for(lambda: clock("foscam").get("state") == "ok", 90, 2, "uret sat")
    st = foscam()
    assert abs(st["clock"]) <= 3, st["clock"]
    assert st["time"]["timeSource"] == "1" and st["time"]["dateFormat"] == "0" and st["time"]["timeFormat"] == "1", st["time"]
    k = clock("foscam")
    assert k["set_at"] and abs(k["was"] + 173000000) < 3700, k          # 1 h: summer time in 2021


def test_n2(world):
    """N2 ONVIF camera: a wrong clock is corrected; a clock that is right (under 5 s off) is left alone"""
    wait_for(lambda: clock("onvif").get("state") == "ok", 90, 2, "clock read")
    n = onvif()["clock_sets"]
    onvif(clock=3.0)
    assert set_now("onvif")["state"] == "ok" and onvif()["clock_sets"] == n, "the clock was right and must not be touched"
    onvif(clock=-3600.0)
    st = set_now("onvif")
    assert st["state"] == "ok" and abs(st["was"] + 3600) < 5, st
    assert onvif()["clock_sets"] == n + 1 and abs(onvif()["clock"]) <= 3


def test_n3(page):
    """N3 The camera card shows that the clock was set and how far off it was"""
    pg = page().open("cameras", 3000)
    txt = pg.js("document.querySelector(\".camcard[data-id='foscam']\").innerText")
    assert re.search(r"kameraets ur: sat .* \(gik \d år forkert\)", txt), txt
    assert "gik 1 time forkert" in pg.js("document.querySelector(\".camcard[data-id='onvif']\").innerText")


def test_n4(page):
    """N4 If the camera does not keep the time, the card says so, and the camera still records"""
    onvif(clock=7200.0, clock_stuck=True)
    try:
        st = set_now("onvif")
        assert st["state"] == "fejl" and "beholdt ikke tiden" in st["error"] and "2 timer" in st["error"], st
        pg = page().open("cameras", 3000)
        assert "beholdt ikke tiden" in pg.js("document.querySelector(\".camcard[data-id='onvif']\").innerText")
        assert next(c for c in api("api/cameras") if c["id"] == "onvif")["recorder"]["state"] == "recording"
    finally:
        onvif(clock_stuck=False)
        assert set_now("onvif")["state"] == "ok"


def test_n6(world):
    """N6 Reolink: ignores the time over ONVIF, so the clock is set through the camera's own API; time zone and format are kept"""
    k = wait_for(lambda: clock("dor") if clock("dor").get("state") == "ok" else None, 90, 2, "uret sat")
    assert abs(k["was"] + 75) < 4, k
    log = fake("/_test/reolink")
    assert [x for x in log if isinstance(x, str)] == ["Login", "GetTime", "SetTime", "Logout"], log
    sent = next(x for x in log if isinstance(x, dict))
    assert sent["Dst"] == {"enable": 1, "offset": 1} and sent["Time"]["timeZone"] == -3600 and sent["Time"]["timeFmt"] == "DD/MM/YYYY"


def test_n7(world):
    """N7 The clock drifts again later (no time server): the recurring check corrects it by itself, without anyone doing anything"""
    sets = foscam()["clock_sets"], onvif()["clock_sets"]
    foscam(clock=-40.0)
    onvif(clock=95.0)
    wait_for(lambda: abs(foscam()["clock"]) <= 3 and abs(onvif()["clock"]) <= 3, 60, 1, "both clocks corrected again")
    assert (foscam()["clock_sets"], onvif()["clock_sets"]) == (sets[0] + 1, sets[1] + 1)
    k = wait_for(lambda: clock("foscam") if abs((clock("foscam").get("was") or 0) + 40) < 25 else None, 10, 1, "status")
    assert k["state"] == "ok", k
