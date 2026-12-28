"""N. Kameraernes ur (0.21.0) – bruger K-kameraerne fra test_75"""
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
    """N1 Foscam uden internet (uret flere år bagud): uret sættes selv, og kameraets øvrige tidsvalg bevares"""
    wait_for(lambda: clock("foscam").get("state") == "ok", 90, 2, "uret sat")
    st = foscam()
    assert abs(st["clock"]) <= 3, st["clock"]
    assert st["time"]["timeSource"] == "1" and st["time"]["dateFormat"] == "0" and st["time"]["timeFormat"] == "1", st["time"]
    k = clock("foscam")
    assert k["set_at"] and abs(k["was"] + 173000000) < 3700, k          # 1 h: summer time in 2021


def test_n2(world):
    """N2 ONVIF-kamera: et forkert ur rettes; et ur der passer (under 5 s forkert) røres ikke"""
    wait_for(lambda: clock("onvif").get("state") == "ok", 90, 2, "uret læst")
    n = onvif()["clock_sets"]
    onvif(clock=3.0)
    assert set_now("onvif")["state"] == "ok" and onvif()["clock_sets"] == n, "uret passede og skulle ikke røres"
    onvif(clock=-3600.0)
    st = set_now("onvif")
    assert st["state"] == "ok" and abs(st["was"] + 3600) < 5, st
    assert onvif()["clock_sets"] == n + 1 and abs(onvif()["clock"]) <= 3


def test_n3(page):
    """N3 Kamerakortet viser, at uret er sat, og hvor meget det gik forkert"""
    pg = page().open("cameras", 3000)
    txt = pg.js("document.querySelector(\".camcard[data-id='foscam']\").innerText")
    assert re.search(r"kameraets ur: sat .* \(gik \d år forkert\)", txt), txt
    assert "gik 1 time forkert" in pg.js("document.querySelector(\".camcard[data-id='onvif']\").innerText")


def test_n4(page):
    """N4 Beholder kameraet ikke tiden, står det på kortet, og kameraet optager stadig"""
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
    """N6 Reolink: ignorerer tiden over ONVIF, så uret sættes via kameraets eget API; tidszone og format bevares"""
    k = wait_for(lambda: clock("dor") if clock("dor").get("state") == "ok" else None, 90, 2, "uret sat")
    assert abs(k["was"] + 75) < 4, k
    log = fake("/_test/reolink")
    assert [x for x in log if isinstance(x, str)] == ["Login", "GetTime", "SetTime", "Logout"], log
    sent = next(x for x in log if isinstance(x, dict))
    assert sent["Dst"] == {"enable": 1, "offset": 1} and sent["Time"]["timeZone"] == -3600 and sent["Time"]["timeFmt"] == "DD/MM/YYYY"
