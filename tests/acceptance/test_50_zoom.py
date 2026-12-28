"""D. Forstørret kamera ("zoom")"""
import time

from conftest import api, colour_is, BASE, http
from test_40_timeline import a_recording

CUR_VIDEO = "(() => { const l = document.querySelector('#v-live video'); if (Video.live && l) return l; return Video.vids[Video.idx]; })()"


def frames(pg):
    return pg.js(f"__frames({CUR_VIDEO})")


def colour(pg):
    return pg.js(f"__colour({CUR_VIDEO})")


def open_cam(pg, cam, t=None):
    pg.js(f"Video.openCam('{cam}', {'null' if t is None else t})")


def test_d1(page):
    """D1 Live: rigtig video der bevæger sig, mærket viser ● LIVE og knappen ⏸"""
    pg = page().open()
    open_cam(pg, "have"); pg.wait(5000)
    a = frames(pg); pg.wait(3000); b = frames(pg)
    assert (b - a) / 3 >= 5, f"{(b - a) / 3:.1f} billeder/s"
    assert colour_is(colour(pg), "have"), colour(pg)
    assert pg.js("$('#v-badge').textContent").startswith("● LIVE")
    assert pg.js("$('#v-play').textContent") == "⏸"


def test_d2(page):
    """D2 Pause fryser live-billedet, ▶ går tilbage til live"""
    pg = page().open()
    open_cam(pg, "dor"); pg.wait(4000)
    pg.p.click("#v-play"); pg.wait(500)
    assert "pause" in pg.js("$('#v-badge').textContent")
    a = pg.js("document.querySelector('#v-live video').currentTime"); pg.wait(1500)
    assert pg.js("document.querySelector('#v-live video').currentTime") == a
    pg.p.click("#v-play"); pg.wait(4000)
    assert pg.js("$('#v-badge').textContent").startswith("● LIVE")
    a = frames(pg); pg.wait(2000)
    assert frames(pg) > a


def test_d3(page):
    """D3 Afspilning: video inden for 8 s, bevæger sig, rigtigt kamera, uret følger videoen"""
    t = a_recording("dor", 60)
    # start 1 s into a recording: the frame counter belongs to one <video>, and the player changes to the other one
    # at the next recording, which made this measurement fail at random (crossing the boundary is D4)
    seg = next(s for s in api(f"api/segments?camera=dor&start={t - 60}&end={t + 60}")
               if s["start"] <= t <= s["end"] and s["end"] - s["start"] >= 8)
    t = seg["start"] + 1
    pg = page().open()
    open_cam(pg, "dor", t)
    t0 = time.time()
    while time.time() - t0 < 8 and not pg.js(f"{CUR_VIDEO}.currentTime > 0 && !{CUR_VIDEO}.paused"):
        pg.wait(250)
    assert pg.js(f"!{CUR_VIDEO}.paused"), "video startede ikke inden for 8 s"
    start_clock, start_wall = pg.js("Video.cur()"), time.time()
    a = frames(pg); pg.wait(4000); b = frames(pg)
    if (b - a) / 4 < 5:          # the 2-core test machine is sometimes busy with the other recordings: measure once more
        a = frames(pg); pg.wait(4000); b = frames(pg)
    assert (b - a) / 4 >= 5, f"{(b - a) / 4:.1f} billeder/s"
    assert colour_is(colour(pg), "dor"), colour(pg)
    assert abs(start_clock - t) < 3, start_clock - t
    moved = pg.js("Video.cur()") - start_clock
    assert abs(moved - (time.time() - start_wall)) < 3, moved


def test_d4(page):
    """D4 Afspilning fortsætter over grænsen mellem to optagelser"""
    t = a_recording("dor", 80)
    segs = api(f"api/segments?camera=dor&start={t - 30}&end={t + 30}")
    s = next(s for s in segs if s["start"] <= t <= s["end"])
    pg = page().open()
    open_cam(pg, "dor", s["end"] - 3); pg.wait(9000)
    assert pg.js("Video.cur()") > s["end"] + 2, "afspilningen gik ikke videre til næste optagelse"
    assert pg.js(f"!{CUR_VIDEO}.paused")


def test_d5(page):
    """D5 Hastighed 2× afspiller ca. dobbelt så hurtigt"""
    t = a_recording("dor", 120)
    pg = page().open()
    open_cam(pg, "dor", t); pg.wait(4000)
    pg.p.select_option("#v-speed", "2"); pg.wait(500)
    a = pg.js("Video.cur()"); pg.wait(4000)
    moved = pg.js("Video.cur()") - a
    assert 6 <= moved <= 10, moved


def test_d6(page):
    """D6 ← Tilbage (og Esc) går tilbage til væggen"""
    pg = page().open()
    open_cam(pg, "have"); pg.wait(1500)
    assert pg.p.is_visible("#v-back")
    pg.p.click("#v-back"); pg.wait(1000)
    assert pg.js("Video.mode") == "wall"
    open_cam(pg, "have"); pg.wait(1500)
    pg.p.keyboard.press("Escape"); pg.wait(1000)
    assert pg.js("Video.mode") == "wall"


def test_d7(page):
    """D7 ⬇ henter det aktuelle klip"""
    t = a_recording("dor", 60)
    pg = page().open()
    open_cam(pg, "dor", t); pg.wait(3000)
    with pg.p.expect_download() as dl:
        pg.p.click("#v-download")
    path = dl.value.path()
    assert open(path, "rb").read(8)[4:8] == b"ftyp"


def test_d8(page):
    """D8 Dyb link #play=<kamera>@<tid> åbner optagelsen ved tidspunktet"""
    t = a_recording("have", 60)
    pg = page()
    pg.p.goto(BASE + f"#play=have@{int(t)}"); pg.wait(5000)
    assert pg.js("[Video.mode, Video.cam]") == ["single", "have"]
    assert abs(pg.js("Video.cur()") - t) < 8


def test_d9(page, world):
    """D9 👍/👎 ved en hændelse gemmes på hændelsen og kan fjernes igen"""
    ev = world.get("ev_have")
    assert ev, "kræver G1"
    pg = page().open()
    open_cam(pg, "have", ev["start"] + 1); pg.wait(3000)
    pg.js("Video.setPlaying(false); Video.vids.forEach(v => v.pause())"); pg.wait(300)
    pg.js("Video.verdictUpdate()")
    assert pg.p.is_visible("#v-verdict")
    pg.p.click("#v-verdict .vbtn:has-text('👍')"); pg.wait(800)
    get = lambda: next(e for e in api(f"api/events?camera=have&start={ev['start'] - 1}&end={ev['start'] + 1}") if e["id"] == ev["id"])
    assert get()["verdict"] == "ok"
    pg.p.click("#v-verdict .vbtn:has-text('👍')"); pg.wait(800)
    assert not get()["verdict"]


def test_d10(page, world):
    """D10 Mangler en optagelsesfil, springer afspilningen videre"""
    import os
    t = a_recording("dor", 150)
    segs = api(f"api/segments?camera=dor&start={t - 30}&end={t + 40}")
    s = next(s for s in segs if s["start"] <= t <= s["end"])
    f = os.path.join(world["storage"], s["path"])
    os.rename(f, f + ".gone")
    try:
        pg = page().open()
        open_cam(pg, "dor", s["start"] + 1); pg.wait(9000)
        assert pg.js("Video.cur()") > s["end"], "afspilningen hang ved den manglende fil"
    finally:
        os.rename(f + ".gone", f)
